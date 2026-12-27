import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import measure


def record(**more):
    return {"fatal": "", "errors": [], "queries": [], "http": [], "nested": [], "cpu": 40, "memory": 10,
            "limit": 256, "count": 5, **more}


def query(times, same=1, slowest=1):
    return {"times": times, "same": same, "slowest": slowest}


class CompareTest(unittest.TestCase):
    def compare(self, before, after, runs=5):
        return "\n".join(measure.compare({"before": [record(**before)] * runs, "after": [record(**after)] * runs}))

    def test_no_change(self):
        self.assertEqual(self.compare({}, {}), "")
        self.assertEqual(self.compare({}, {"cpu": 50, "memory": 14}), "")  # noise
        self.assertEqual(self.compare({"nested": {"init": 2}}, {"nested": {"init": 2}}), "")

    def test_new_problems(self):
        text = self.compare({}, {
            "fatal": "Uncaught Error\n#0 trace", "errors": ["a.php:3 Undefined variable $x"], "cpu": 90, "memory": 230,
            "queries": {"a.php f() | SELECT ?": query(4, 4, 80)}, "nested": {"save_post": 9},
            "http": [{"call": "a.php f() | GET localhost/", "waits": True}] * 2,
        })
        for expected in ("NEW  Fatal: Uncaught Error", "NEW  PHP message: a.php:3", "NEW  Slow query: a.php f()",
                         "4 of them identical", "(4 times, was 0)", "NEW  Waits for its own site", "NEW  Same remote call",
                         "NEW  Hook fired inside itself: save_post", "More CPU time: 40 ms before, 90 ms", "More memory",
                         "NEAR THE LIMIT"):
            self.assertIn(expected, text)
        self.assertNotIn("trace", text)

    def test_old_problems_are_not_new(self):
        old = {"queries": {"a.php f() | SELECT ?": query(4)}, "errors": ["a.php:3 Old"]}
        self.assertNotIn("NEW", self.compare(old, old))
        self.assertIn("same as before", self.compare(old, old))
        self.assertIn("gone  PHP message", self.compare(old, {}))
        self.assertIn("(9 times, was 4)", self.compare(old, {"queries": {"a.php f() | SELECT ?": query(9)}}))

    def test_one_run_is_too_few_to_judge_cpu(self):
        self.assertNotIn("CPU", self.compare({}, {"cpu": 900}, runs=1))

    def test_no_measurements(self):
        self.assertEqual(measure.compare({"before": [], "after": []}), [])


class CopyTest(unittest.TestCase):
    def test_copy_has_the_code_before_the_change(self):
        with tempfile.TemporaryDirectory() as folder:
            repo, copy = Path(folder).resolve() / "repo", Path(folder).resolve() / "copy"
            repo.mkdir()
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(repo)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)

            git("init", "-b", "main")
            for name in ("same.php", "edited.php", "committed.php", "deleted.php"):
                (repo / name).write_text("old")
            (repo / ".gitignore").write_text("vendor\n")
            git("add", "-A")
            git("commit", "-m", "base")
            git("checkout", "-b", "fix/1-x")
            (repo / "committed.php").write_text("new")
            (repo / "added.php").write_text("new")
            git("add", "-A")
            git("commit", "-m", "change")
            (repo / "edited.php").write_text("new")
            (repo / "deleted.php").unlink()
            (repo / "untracked file.php").write_text("new")
            (repo / "vendor").mkdir()
            (repo / "vendor" / "lib.php").write_text("lib")

            measure.copy_before(repo, copy, "main")
            files = {p.relative_to(copy).as_posix(): p.read_text() for p in copy.rglob("*") if p.is_file()}
            self.assertEqual(files, {"same.php": "old", "edited.php": "old", "committed.php": "old", "deleted.php": "old",
                                     ".gitignore": "vendor\n", "vendor/lib.php": "lib", measure.MARKER: ""})
            self.assertEqual((repo / "edited.php").read_text(), "new")


class SafetyTest(unittest.TestCase):
    def test_only_local_sites(self):
        for url in ("http://localhost:8080", "https://a.local", "http://x.test/wp", "http://127.0.0.1"):
            self.assertTrue(measure.is_local(url), url)
        for url in ("https://example.com", "https://localhost.example.com", "https://notlocal", "https://a.local@example.com"):
            self.assertFalse(measure.is_local(url), url)

    def test_never_deletes_a_folder_that_is_not_ours(self):
        with tempfile.TemporaryDirectory() as folder:
            site = object.__new__(measure.Site)
            site.copy, site.probe = Path(folder) / "x-wp-agent-before", Path(folder) / "mu" / "probe.php"
            site.copy.mkdir()
            with self.assertRaises(SystemExit):
                site.remove()
            self.assertTrue(site.copy.exists())
            (site.copy / measure.MARKER).touch()
            site.remove()
            self.assertFalse(site.copy.exists())

    @unittest.skipUnless(shutil.which("php"), "needs PHP")
    def test_probe_is_valid_and_does_nothing_without_the_token(self):
        probe = str(ROOT / "scripts" / "probe.php")
        self.assertEqual(subprocess.run(["php", "-l", probe], capture_output=True).returncode, 0)
        result = subprocess.run(["php", probe], capture_output=True, text=True, env={**os.environ, "WP_AGENT": '{"token":"x"}'})
        self.assertEqual((result.returncode, result.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
