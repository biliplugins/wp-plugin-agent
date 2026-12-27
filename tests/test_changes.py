import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import changes
import config as config_file
import release


def pull(number, title, base="main", merged="2026-12-20"):
    return {"number": number, "title": title, "body": f"Fixes #{number + 100}", "merged_at": merged,
            "base": {"ref": base}, "head": {"ref": f"fix/{number}"}}


def milestone(number, title, state="open", still_open=0):
    return {"number": number, "title": title, "state": state, "open_issues": still_open}


class VersionTest(unittest.TestCase):
    def test_checks_the_wanted_version(self):
        self.assertEqual(changes.next_version("1.9.0", "v1.10.0", {}, "patch"), ("1.10.0", ""))
        for wanted in ("1.9.2", "1.11.0", "1.10.1", "3.0.0"):
            self.assertIn("SKIPS", changes.next_version("1.9.0", wanted, {}, "patch")[1], wanted)
        for wanted in ("1.9.0", "1.8.9", "0.10.0", "1.9", "1.9.x", "latest"):
            with self.subTest(wanted), self.assertRaises(release.ReleaseError):
                changes.next_version("1.9.0", wanted, {}, "patch")

    def test_suggests_the_next_open_milestone(self):
        planned = {(2, 0, 0): milestone(1, "2.0"), (1, 10, 0): milestone(2, "v1.10.0"),
                   (1, 9, 1): milestone(3, "1.9.1", "closed"), (1, 8, 0): milestone(4, "1.8.0")}
        self.assertEqual(changes.next_version("1.9.0", "", planned, "patch")[0], "1.10.0")
        self.assertEqual(changes.next_version("1.9.0", "", {}, "minor")[0], "1.10.0")


class ChangesTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()) / "plugin"
        self.addCleanup(shutil.rmtree, self.repo.parent)
        shutil.copytree(FIXTURES / "plugin", self.repo)
        (self.repo / "readme.txt").write_text("Stable tag: 1.2.3\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.git("tag", "v1.2.3")
        self.git("commit", "-q", "--allow-empty", "-m", "more")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.milestones, self.in_milestone = [], []
        self.since = [pull(1, "Fix crash"), pull(2, "Add export")]

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True)

    def api(self, method, path, data=None):
        self.assertEqual(method, "GET")  # it only reads
        if path.startswith("/milestones"):
            return self.milestones
        if path.startswith("/issues?milestone=7"):
            return [{"number": pr["number"], "pull_request": {"merged_at": pr["merged_at"]}} for pr in self.in_milestone] \
                + [{"number": 50}]  # an issue, not a pull request
        if path.startswith("/pulls/"):
            return next(pr for pr in self.in_milestone if pr["number"] == int(path.split("/")[2]))
        return self.since if path.endswith("/pulls") else []

    def run_main(self, *extra):
        with mock.patch.object(sys, "argv", ["changes.py", "--config", str(FIXTURES / "wp-plugin-agent.yml"), *extra]), \
                mock.patch.dict("os.environ", BASE_BRANCH="main"), mock.patch("github.api", self.api), \
                contextlib.chdir(self.repo), contextlib.redirect_stdout(io.StringIO()) as printed:
            changes.main()
        return printed.getvalue()

    def test_only_from_the_default_branch_on_github(self):
        def refused(reason):
            with self.assertRaises(SystemExit) as error:
                self.run_main()
            self.assertIn(reason, str(error.exception))

        self.git("checkout", "-q", "-b", "fix/1-x")
        refused("This is the branch “fix/1-x”")
        self.git("checkout", "-q", "main")
        self.run_main()
        self.git("commit", "-q", "--allow-empty", "-m", "not pushed")
        refused("not the same here as on GitHub")

    def test_milestone_first(self):
        self.milestones = [milestone(7, "V1.3.0", still_open=2)]
        self.in_milestone = [pull(2, "Add export"), pull(3, "Other branch", base="dev"), pull(4, "Not merged", merged=None)]
        chosen, others = self.run_main().split("NOT in the milestone")
        self.assertIn("Next version: 1.3.0", chosen)
        self.assertIn("#2  Add export  (fix/2, issue #102)", chosen)
        self.assertNotIn("#3", chosen + others)
        self.assertNotIn("#4", chosen + others)
        self.assertIn("#1  Fix crash", others)
        self.assertIn("still has 2 open", others)

    def test_otherwise_since_the_last_release(self):
        self.milestones = [milestone(7, "1.3.0")]
        text = self.run_main()
        self.assertIn("No merged pull request in the milestone “1.3.0”. Merged since 1.2.3:\n  #1  Fix crash", text)
        text = self.run_main("--version", "1.2.4")
        self.assertIn("No milestone for 1.2.4. Merged since 1.2.3:\n  #1  Fix crash", text)

    def test_without_a_tag(self):
        self.git("tag", "-d", "v1.2.3")
        with self.assertRaises(SystemExit) as error:
            self.run_main()
        self.assertIn("no tag for the current version", str(error.exception))
        self.milestones, self.in_milestone = [milestone(7, "1.3.0")], [pull(2, "Add export")]
        self.assertIn("#2  Add export", self.run_main())  # the milestone is enough

    def test_shows_files_that_disagree(self):
        (self.repo / "readme.txt").write_text("Stable tag: 1.2.2\n")
        self.assertIn("readme.txt says 1.2.2  DIFFERENT from 1.2.3", self.run_main())
        self.git("tag", "1.2.4")
        self.assertIn("ALREADY A TAG for 1.2.4", self.run_main())


if __name__ == "__main__":
    unittest.main()
