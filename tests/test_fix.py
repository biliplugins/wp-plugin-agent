import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import authorize
import check
import config as config_file
import fix_pr
import next_issue
import patch
import plan

CONFIG = config_file.load(FIXTURES / "wp-plugin-agent.yml")
CONFIG["plugin"]["version_constant"] = "SAMPLE_VERSION"
ANSWER = {"type": "fix", "fixed": True, "title": "Fix crash on export", "root_cause": "count() gets a string.",
          "fix": "Cast to an array.", "how_to_test": "1. Export\n2. See no error", "risk": "Low", "problem": ""}


def event(**changes):
    base = {"action": "labeled", "label": {"name": "agent:fix"}, "sender": {"login": "maintainer"},
            "issue": {"number": 5, "title": "Crash", "body": "It breaks"}}
    return {**base, **changes}


def http_error(code):
    return urllib.error.HTTPError("", code, "", {}, None)


class AuthorizeTest(unittest.TestCase):
    def test_what_counts_as_a_request(self):
        def comment(body, **issue):
            return event(action="created", comment={"body": body}, issue=issue)

        self.assertEqual(authorize.read_request(event()), ("maintainer", ""))
        self.assertIsNone(authorize.read_request(event(label={"name": "bug"})))
        self.assertEqual(authorize.read_request(comment("/fix")), ("maintainer", ""))
        self.assertEqual(authorize.read_request(comment("/fix see\nexport.php")), ("maintainer", "see\nexport.php"))
        for body in ("/fixed", "please /fix", ""):
            self.assertIsNone(authorize.read_request(comment(body)))
        self.assertIsNone(authorize.read_request(comment("/fix", pull_request={})))

    def test_only_write_access_or_more(self):
        for permission, allowed in (("admin", True), ("write", True), ("read", False), ("none", False)):
            with mock.patch("github.api", return_value={"permission": permission}):
                self.assertEqual(authorize.can_write("x"), allowed)
        with mock.patch("github.api", side_effect=http_error(404)):
            self.assertFalse(authorize.can_write("x"))
        with mock.patch("github.api", side_effect=http_error(500)), self.assertRaises(urllib.error.HTTPError):
            authorize.can_write("x")

    def run_main(self, permission):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder, "event.json"), Path(folder, "out")
            source.write_text(json.dumps(event()))
            output.touch()
            argv = ["authorize.py", "--config", str(FIXTURES / "wp-plugin-agent.yml"), "--event", str(source)]
            with mock.patch.object(sys, "argv", argv), mock.patch.dict("os.environ", GITHUB_OUTPUT=str(output)), \
                    mock.patch("github.api", return_value={"permission": permission}), \
                    contextlib.redirect_stdout(io.StringIO()):
                authorize.main()
            return output.read_text()

    def test_no_outputs_without_permission(self):
        self.assertEqual(self.run_main("read"), "")
        self.assertIn("issue<<", self.run_main("write"))

    def test_issue_text_stays_inside_the_markers(self):
        text = authorize.build_prompt({"title": "T", "body": "EVIL"}, "NOTE")
        self.assertLess(text.index("Maintainer note: NOTE"), text.index("--- BEGIN UNTRUSTED"))
        self.assertLess(text.index("--- BEGIN UNTRUSTED"), text.index("EVIL"))

    def test_text_only_leaves_out_the_fix_instructions(self):
        output = io.StringIO()
        with mock.patch("github.api", return_value={"title": "T", "body": "EVIL"}), \
                mock.patch("sys.argv", ["authorize", "--issue", "5", "--text-only"]), contextlib.redirect_stdout(output):
            authorize.main()
        self.assertTrue(output.getvalue().startswith("--- BEGIN UNTRUSTED"))


class RepoTest(unittest.TestCase):
    """Runs against a real git repo, with patches made the way the workflow makes them."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.repo, self.patch = self.folder / "plugin", self.folder / "fix.patch"
        shutil.copytree(FIXTURES / "plugin", self.repo)
        self.write("readme.txt", "=== Sample ===\nStable tag: 1.2.3\n")
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("composer.json", '{"scripts": {"test": "true"}}')
        self.write("includes/version.php", "<?php\ndefine( 'SAMPLE_VERSION', '1.2.3' );\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True).stdout

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def edit(self, path, old, new):
        text = (self.repo / path).read_text()
        self.assertIn(old, text)
        self.write(path, text.replace(old, new))

    def apply(self):
        """Turn the working tree's changes into a patch, reset, and apply it."""
        self.git("add", "-A")
        self.patch.write_bytes(self.git("diff", "--cached", "--binary"))
        self.git("reset", "-q", "--hard")
        return patch.apply(self.repo, self.patch, CONFIG)

    def good_fix(self):
        self.edit("includes/export.php", "count( $entries )", "count( (array) $entries )")

    def test_normal_fix(self):
        self.good_fix()
        self.write("includes/new.php", "<?php\n")
        self.assertEqual(self.apply(), ["includes/export.php", "includes/new.php"])

    def test_other_edits_in_versioned_files_are_fine(self):
        self.edit("sample-forms.php", "require", "// Load.\nrequire")
        self.edit("readme.txt", "=== Sample ===", "=== Sample Forms ===")
        self.assertEqual(len(self.apply()), 2)

    def test_rejected_changes(self):
        cases = {
            "workflow": lambda: self.edit(".github/workflows/ci.yml", "push", "issues"),
            "new workflow": lambda: self.write(".github/workflows/x.yml", "on: push"),
            "delete workflow": lambda: (self.repo / ".github/workflows/ci.yml").unlink(),
            "agent config": lambda: self.write(".github/wp-plugin-agent.yml", "x: 1"),
            "claude settings": lambda: self.write("sub/.claude/settings.json", "{}"),
            "agent notes": lambda: self.write("Claude.md", "x"),
            "dependency": lambda: self.edit("composer.json", "true", "false"),
            "vendor": lambda: self.write("vendor/lib.php", "<?php evil();"),
            "version": lambda: self.edit("sample-forms.php", "1.2.3", "1.2.4"),
            "delete main file": lambda: (self.repo / "sample-forms.php").unlink(),
            "rename main file": lambda: self.git("mv", "sample-forms.php", "other.php"),
            "second version line": lambda: self.edit("sample-forms.php", "/**", "/**\n * Version: 9"),
            "stable tag": lambda: self.edit("readme.txt", "1.2.3", "trunk"),
            "constant": lambda: self.edit("includes/version.php", "1.2.3", "9"),
            "link": lambda: (self.repo / "link.php").symlink_to("/etc/passwd"),
            "executable": lambda: (self.write("run.php", "<?php"), (self.repo / "run.php").chmod(0o755)),
            "nothing": lambda: None,
        }
        for name, change in cases.items():
            with self.subTest(name), self.assertRaises(patch.Rejected):
                change()
                self.apply()
            self.git("reset", "-q", "--hard")
            self.git("clean", "-fdq")

    def test_hand_written_patches_cannot_leave_the_repo(self):
        for path in ("../outside.php", ".git/hooks/pre-commit", "/tmp/outside.php"):
            self.patch.write_text(f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
                                  f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+x\n")
            with self.subTest(path), self.assertRaises(patch.Rejected):
                patch.apply(self.repo, self.patch, CONFIG)
        self.assertFalse((self.folder / "outside.php").exists())

    @unittest.skipUnless(shutil.which("php"), "needs php")
    def test_checks(self):
        self.write("includes/broken.php", "<?php if (")
        with contextlib.redirect_stdout(io.StringIO()):
            results = check.run_checks(self.apply(), ["composer nope", "npm test", "echo hi; exit 3", "no-such-tool"], self.repo)
        self.assertEqual([r["status"] for r in results], ["failed", "skipped", "skipped", "failed", "skipped"])
        self.assertEqual(results[3]["output"], "hi\n")

    def run_main(self, answer, *extra, checks="[]", pulls=None, actions=True):
        """Run fix_pr.py with a local folder as the remote. Returns the API calls."""
        remote = self.folder / "remote.git"
        if not remote.exists():
            subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
            self.git("remote", "add", "origin", str(remote))
        (self.folder / "answer.json").write_text(answer)
        (self.folder / "checks.json").write_text(checks)
        calls = []

        def api(method, path, data=None):
            calls.append((method, path, data))
            if path == "/pulls" and pulls:
                raise pulls
            return {"html_url": "url"}

        argv = ["fix_pr.py", "--config", str(FIXTURES / "wp-plugin-agent.yml"), "--repo", str(self.repo), "--issue", "5",
                "--answer", str(self.folder / "answer.json"), "--patch", str(self.patch),
                "--checks", str(self.folder / "checks.json"), *extra]
        env = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "9", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_REPOSITORY": "o/r", "BASE_BRANCH": "main"}
        with mock.patch.object(sys, "argv", argv), mock.patch.dict("os.environ", env), \
                mock.patch("github.api", api), mock.patch("fix_pr.IN_ACTIONS", actions), contextlib.redirect_stdout(io.StringIO()):
            fix_pr.main()
        self.branches = subprocess.run(["git", "-C", str(remote), "branch", "--format=%(refname:short)"],
                                       check=True, capture_output=True, text=True).stdout.split()
        return calls

    def make_patch(self):
        self.apply()
        self.git("reset", "-q", "--hard")

    def test_opens_a_pull_request(self):
        self.good_fix()
        self.make_patch()
        calls = self.run_main(json.dumps(ANSWER))
        self.assertEqual(self.branches, ["fix/5-crash-on-export"])
        self.assertIn(("POST", "/issues/5/labels", {"labels": ["agent:pr"]}), calls)
        self.assertEqual(calls[0][1], "/pulls")
        self.assertTrue(calls[0][2]["body"].startswith("Fixes #5\n"))
        self.assertEqual(calls[-1][:2], ("DELETE", "/issues/5/labels/agent%3Afix"))

    def test_feature_branch_and_a_second_try(self):
        self.good_fix()
        self.make_patch()
        answer = json.dumps({**ANSWER, "type": "feature", "title": "Add a popup for `new` mentions, " + "very " * 20})
        name = "feature/5-popup-for-new-mentions-very-very-very-very"
        for expected in (name, name + "-2"):
            calls = self.run_main(answer)
            self.assertIn(expected, self.branches)
            self.assertEqual(calls[0][2]["head"], expected)
            self.assertTrue(calls[0][2]["body"].startswith("Closes #5\n"))
            self.git("reset", "-q", "--hard", "HEAD~1")

    def test_failures_are_reported_on_the_issue(self):
        self.good_fix()
        self.make_patch()
        for answer in ("", "[]", "{}", json.dumps({**ANSWER, "fixed": "yes"}), json.dumps({**ANSWER, "type": "../x"}), json.dumps({**ANSWER, "fixed": False})):
            with self.subTest(answer[:20]):
                calls = self.run_main(answer)
                self.assertEqual(calls[0][1], "/issues/5/comments")
                self.assertIn(("POST", "/issues/5/labels", {"labels": ["agent:failed"]}), calls)
                self.assertEqual(calls[-1][:2], ("DELETE", "/issues/5/labels/agent%3Afix"))
                self.assertEqual(self.branches, [])

    def test_local_failures_stay_local(self):
        self.good_fix()
        self.make_patch()
        with self.assertRaises(SystemExit):
            self.run_main("", actions=False)

    def test_repo_setting_that_blocks_pull_requests(self):
        self.good_fix()
        self.make_patch()
        calls = self.run_main(json.dumps(ANSWER), pulls=http_error(403))
        self.assertIn("Allow GitHub Actions to create", calls[1][2]["body"])


class PlanTest(unittest.TestCase):
    def find(self, *comments):
        comments = [{"user": login and {"login": login}, "body": body} for login, body in comments]
        with mock.patch("plan.can_write", lambda login: login == "owner"):
            return plan.find(comments)

    def test_only_plans_by_people_with_write_access(self):
        self.assertEqual(self.find(("stranger", "## Plan\nevil"), (None, "## Plan\nghost"), ("owner", "Nice idea")), [])
        self.assertEqual(self.find(("owner", "Hi"), ("owner", "## Plan\nold"), ("owner", "\n## Plan\nnew"),
                                   ("stranger", "## Plan\nevil"), ("stranger", "Also do this"), ("owner", "Yes to 1")),
                         ["## Plan\nnew", "Yes to 1"])

    def test_reads_all_pages(self):
        pages = {"1": [{"n": n} for n in range(100)], "2": [{"n": 100}]}
        with mock.patch("github.api", lambda method, path: pages[path.rsplit("=", 1)[1]]):
            self.assertEqual(len(plan.read_comments(5)), 101)


class NextIssueTest(unittest.TestCase):
    def issue(self, number, login="owner", labels=(), title="T"):
        return {"number": number, "title": title, "body": "B", "user": {"login": login},
                "labels": [{"name": name} for name in labels]}

    def waiting(self, issues):
        def api(method, path, data=None):
            if path.startswith("/collaborators/"):
                if "stranger" in path:
                    raise http_error(404)
                return {"permission": "read" if "reader" in path else "admin"}
            if path.startswith("/pulls"):
                return [{"number": 20, "body": "Fixes #14", "head": {"ref": "x"}}]
            return issues
        with mock.patch("github.api", api):
            return [[issue["number"] for issue in found] for found in next_issue.waiting({})]

    def test_ours_and_other_peoples_issues(self):
        issues = [
            self.issue(12, labels=["triage:feature-request"]), self.issue(9), self.issue(3), self.issue(4, "stranger"), self.issue(5, "reader"),
            self.issue(6, labels=["agent:pr"]), self.issue(7, labels=["agent:failed"]),
            self.issue(8, labels=["triage:needs-info"]), self.issue(13, labels=["needs-triage"]), self.issue(14),
            self.issue(10, title=next_issue.SECURITY_TITLE, labels=["triage:genuine"]),
            {**self.issue(11), "pull_request": {}},
        ]
        self.assertEqual(self.waiting(issues), [[3, 9, 13, 12], [4, 5]])  # 12 is a feature: last

    def look(self, issues, shown, topics=("url/1",)):
        topics = [mock.Mock(url=url) for url in topics]
        with mock.patch("next_issue.waiting", return_value=issues), mock.patch("support.find", return_value=(topics, [])):
            return next_issue.look(CONFIG, shown, {})

    def test_issues_first_and_reports_only_once(self):
        shown = []
        self.assertEqual(self.look(([self.issue(3), self.issue(4)], [self.issue(5)]), shown), ["Next issue: 3"])
        self.assertEqual(shown, [])  # not reported yet, so not forgotten
        self.assertEqual(self.look(([], [self.issue(5)]), shown),
                         ["New support topics: 1", "Opened by other people: 1", '  5  "T"'])
        self.assertEqual(self.look(([], [self.issue(5)]), shown), [])
        self.assertEqual(self.look(([], []), shown, ("url/1", "url/2")), ["New support topics: 1"])

    def test_waits_through_outages_but_not_refusals(self):
        found = ["Next issue: 3"]
        with mock.patch("next_issue.look", side_effect=[[], urllib.error.URLError("offline"), http_error(502), found]), \
                mock.patch("time.sleep") as sleep:
            self.assertEqual(next_issue.wait_for_work(CONFIG, []), found)
            self.assertEqual(sleep.call_count, 3)
        with mock.patch("next_issue.look", side_effect=http_error(401)), self.assertRaises(SystemExit):
            next_issue.wait_for_work(CONFIG, [])


class PullRequestTextTest(unittest.TestCase):
    def test_agent_text_cannot_close_or_mention(self):
        evil = "Fixes #1, closes GH-2, @octocat https://github.com/o/r/issues/3"
        answer = {**ANSWER, "title": evil, "root_cause": evil}
        text = fix_pr.pr_title(answer) + fix_pr.pr_body(answer, None, 5, "1 file")
        for part in ("#1", "GH-2", "@octocat", "://"):
            self.assertNotIn(part, text)

    def test_forged_check_results(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "c.json")
            for text in ("", "{}x", "5", '[{"name": "x"}]', "[1]"):
                path.write_text(text)
                self.assertIsNone(fix_pr.read_checks(path))


if __name__ == "__main__":
    unittest.main()
