import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
PLUGIN = ROOT / "plugin"
sys.path.insert(0, str(ROOT / "scripts"))

import config as config_file
import guard
import fix_pr
import triage


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve() / "plugin"
        self.addCleanup(shutil.rmtree, self.repo.parent)
        shutil.copytree(FIXTURES / "plugin", self.repo)
        (self.repo / ".github").mkdir()
        shutil.copy(FIXTURES / "wp-plugin-agent.yml", self.repo / ".github")
        (self.repo / "readme.txt").write_text("Stable tag: 1.2.3\nHello\n")

    def run_guard(self, path, **tool_input):
        call = {"cwd": str(self.repo), "tool_input": {"file_path": str(path), **tool_input}}
        return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "guard.py")], input=json.dumps(call), text=True,
                              capture_output=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.repo)}).returncode

    def edit(self, path, old, new, **more):
        return self.run_guard(self.repo / path, old_string=old, new_string=new, **more)

    def test_allows_normal_work(self):
        self.assertEqual(self.edit("includes/export.php", "count( $entries )", "0"), 0)
        self.assertEqual(self.edit("readme.txt", "Hello", "Bye"), 0)
        self.assertEqual(self.edit("sample-forms.php", "require", "// x\nrequire"), 0)
        self.assertEqual(self.run_guard(self.repo / "includes/new.php", content="<?php"), 0)
        self.assertEqual(self.run_guard(self.repo / ".wp-agent/answer.json", content="{}"), 0)
        self.assertEqual(self.run_guard("/tmp/elsewhere.txt", content="x"), 0)

    def test_blocks_protected_edits(self):
        self.assertEqual(self.edit("sample-forms.php", "1.2.3", "1.2.4"), 2)
        self.assertEqual(self.edit("readme.txt", "1.2.3", "9", replace_all=True), 2)
        self.assertEqual(self.run_guard(self.repo / "sample-forms.php", content="<?php"), 2)
        for path in (".github/workflows/x.yml", "includes/../.github/x.yml", ".github/wp-plugin-agent.yml", "composer.json"):
            self.assertEqual(self.run_guard(self.repo / path, content="x"), 2, path)
        (self.repo / "link").symlink_to(self.repo / ".github")
        self.assertEqual(self.run_guard(self.repo / "link/x.yml", content="x"), 2)

    def test_blocks_when_it_cannot_check(self):
        (self.repo / ".github/wp-plugin-agent.yml").unlink()
        self.assertEqual(self.edit("readme.txt", "Hello", "Bye"), 2)


class WatchGuardTest(unittest.TestCase):
    def allowed(self, tool, agent="wp-plugin-agent:fixer", **tool_input):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / ".wp-agent" / "work").mkdir(parents=True)
            (root / ".wp-agent" / "work" / "link").symlink_to("/etc")
            call = {"tool_name": tool, "tool_input": tool_input, "cwd": str(root), "agent_type": agent}
            return guard.watch_problem(call, root) is None

    def test_fixer_stays_in_the_copy(self):
        work = ".wp-agent/work"
        for tool, tool_input in (
            ("Read", {"file_path": f"{work}/a.php"}), ("Edit", {"file_path": f"{work}/a.php"}),
            ("Read", {"file_path": ".wp-agent/task.md"}), ("Write", {"file_path": ".wp-agent/answer.json"}),
            ("Grep", {"pattern": "/x|../", "path": work}), ("Glob", {"pattern": "**/*.php", "path": work}),
        ):
            with self.subTest(tool, **tool_input):
                self.assertTrue(self.allowed(tool, **tool_input))
        for tool, tool_input in (
            ("Read", {"file_path": "wp-config.php"}), ("Read", {"file_path": "/etc/passwd"}),
            ("Read", {"file_path": f"{work}/../../.env"}), ("Read", {"file_path": f"{work}/link/passwd"}),
            ("Read", {"file_path": f"{work}/.git/config"}), ("Write", {"file_path": f"{work}/.git/config"}),
            ("Write", {"file_path": "a.php"}), ("Write", {"file_path": ".wp-agent/task.md"}),
            ("Grep", {"pattern": "x"}), ("Grep", {"pattern": "x", "path": "/"}),
            ("Glob", {"pattern": "/etc/*", "path": work}), ("Glob", {"pattern": "../../*", "path": work}),
            ("Grep", {"pattern": "x", "path": work, "glob": "../*"}),
        ):
            with self.subTest(tool, **tool_input):
                self.assertFalse(self.allowed(tool, **tool_input))

    def test_plugin_hook_only_stops_the_fixer(self):
        hook = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual((hook["command"], hook["args"]), ("${CLAUDE_PLUGIN_ROOT}/run.sh", ["guard", "--fixer"]))
        for agent, text, code in (("wp-plugin-agent:fixer", "", 2), ("Explore", "", 0), (None, "", 0),
                                  (None, "about wp-plugin-agent:fixer", 0)):
            call = {"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts", "note": text}, "cwd": str(ROOT)}
            if agent:
                call["agent_type"] = agent
            done = subprocess.run([PLUGIN / "run.sh", *hook["args"]], input=json.dumps(call), text=True, capture_output=True,
                                  env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)})
            self.assertEqual(done.returncode, code, (agent, text, done.stderr))

    def test_main_session_can_read_but_not_edit(self):
        self.assertTrue(self.allowed("Read", agent="", file_path="a.php"))
        self.assertFalse(self.allowed("Edit", agent="", file_path="a.php"))


class FilesTest(unittest.TestCase):
    def test_example_config_is_valid(self):
        config_file.load(ROOT / "examples" / "wp-plugin-agent.yml")

    def test_setup_config_is_valid(self):
        text = (PLUGIN / "skills" / "setup" / "SKILL.md").read_text()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wp-plugin-agent.yml"
            path.write_text(re.search(r"```yaml\n(.*?)```", text, re.S)[1])
            config_file.load(path)

    def test_readme_lists_every_command_and_links_work(self):
        listed = set(re.findall(r"^\| `/wp-plugin-agent:(\w+)", (ROOT / "README.md").read_text(), re.M))
        self.assertEqual(listed, {skill.parent.name for skill in PLUGIN.glob("skills/*/SKILL.md")})
        for page in (ROOT / "README.md", ROOT / "docs" / "github-actions.md"):
            for link in re.findall(r"\]\((?!http)([^)]+)\)", page.read_text()):
                name, _, heading = link.partition("#")
                target = page.parent / name if name else page
                self.assertTrue(target.exists(), f"{page.name}: {link}")
                if heading:
                    titles = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
                    slugs = {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles}
                    self.assertIn(heading, slugs, f"{page.name}: {link}")

    def test_agents_that_only_read_have_no_other_tools(self):
        for name in ("triager", "debugger"):
            self.assertIn("\ntools: Read, Grep, Glob\n", (PLUGIN / "agents" / f"{name}.md").read_text())

    def test_example_workflow_passes_every_secret(self):
        def load(path):
            return yaml.safe_load((ROOT / path).read_text())

        accepted = load(".github/workflows/agent.yml")[True]["workflow_call"]["secrets"]  # YAML reads `on` as true
        job = load("examples/caller-workflow.yml")["jobs"]["agent"]
        self.assertEqual(set(job["secrets"]), set(accepted))
        wanted = {}
        for inner in load(".github/workflows/agent.yml")["jobs"].values():
            for scope, level in inner["permissions"].items():
                wanted[scope] = max(wanted.get(scope, ""), level)  # "write" sorts after "read"
        self.assertEqual(job["permissions"], wanted)

    def test_shared_files_are_links_not_copies(self):
        for name in ("scripts", "prompts", "examples", "requirements.txt"):
            self.assertEqual((PLUGIN / name).resolve(), ROOT / name)

    def test_skills_only_call_scripts_that_exist(self):
        for skill in PLUGIN.glob("skills/*/SKILL.md"):
            for name in re.findall(r'run\.sh" ([a-z_]+)', skill.read_text()):
                self.assertTrue(name in ("clone", "diff") or (ROOT / "scripts" / f"{name}.py").exists(), f"{skill}: {name}")

    def test_fix_prompt_and_workflow_have_the_same_fields(self):
        prompt = set(re.findall(r"^- `(\w+)`:", (ROOT / "prompts" / "fix.md").read_text(), re.M))
        schema = re.search(r"--json-schema '(.*)'", (ROOT / ".github" / "workflows" / "agent.yml").read_text())[1]
        self.assertEqual(prompt, set(json.loads(schema)["required"]))
        self.assertEqual(prompt, {"type", "fixed", *fix_pr.TEXT_FIELDS})

    def test_triage_prompt_describes_every_field(self):
        text = (ROOT / "prompts" / "triage.md").read_text()
        for field in triage.SCHEMA["required"]:
            self.assertIn(f"- `{field}`:", text)
        for verdict in triage.VERDICTS:
            self.assertIn(f"- `{verdict}`:", text)


if __name__ == "__main__":
    unittest.main()
