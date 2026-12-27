import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import deploy

CONFIG = "plugin:\n  slug: sample-forms\n  main_file: sample-forms.php\nnotify:\n  assignee: octocat\n"
MAIN = "<?php\n/**\n * Plugin Name: Sample\n * Version: {}\n */\n"


def run(*args):
    return subprocess.run([str(arg) for arg in args], check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(shutil.which("svnadmin") and shutil.which("rsync"), "needs SVN and rsync")
class DeployTest(unittest.TestCase):
    """Publishes a real git tag to a local SVN repo that stands in for wordpress.org."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        run("svnadmin", "create", self.folder / "svn")
        self.url = f"file://{self.folder}/svn/sample-forms"
        old = self.folder / "old"
        for name, text in {"trunk/sample-forms.php": MAIN.format("1.2.3"), "trunk/gone.php": "x", "trunk/readme.txt": "Stable tag: 1.2.3\n",
                           "tags/1.2.3/sample-forms.php": "x", "assets/icon.svg": "old"}.items():
            (old / name).parent.mkdir(parents=True, exist_ok=True)
            (old / name).write_text(text)
        run("svn", "import", "-q", old, self.url, "-m", "start")

        self.repo = self.folder / "repo"
        run("git", "init", "-q", "-b", "main", self.repo)
        run("git", "init", "-q", "--bare", self.folder / "github.git")
        os.chdir(self.repo)
        run("git", "remote", "add", "origin", self.folder / "github.git")
        for name, text in {".github/wp-plugin-agent.yml": CONFIG, "sample-forms.php": MAIN.format("1.2.4"),
                           "readme.txt": "Stable tag: 1.2.4\n", "includes/a@2x.php": "new", "src/app.js": "source",
                           ".distignore": "# tools\n/src\n.distignore\n", ".wp-agent/.gitignore": "*", "lib/x.o": "ignored by SVN",
                           ".gitignore": "build\n"}.items():
            self.write(name, text)
        self.tag("v1.2.4")

    def write(self, name, text):
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(text)

    def tag(self, name):
        run("git", "add", "-A")
        run("git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        run("git", "tag", "-f", name)
        run("git", "push", "-q", "-f", "origin", "main", "--tags")

    def deploy(self, *extra, version="1.2.4"):
        with mock.patch.object(sys, "argv", ["deploy.py", "--version", version, *extra]), \
                mock.patch.dict("os.environ", WP_AGENT_SVN_URL=self.url), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            deploy.main()
        return printed.getvalue()

    def refused(self, reason, *extra, **more):
        with self.assertRaises(SystemExit) as error:
            self.deploy(*extra, **more)
        self.assertIn(reason, str(error.exception))

    def published(self, path):
        return sorted(line for line in run("svn", "ls", "-R", f"{self.url}/{path}").split() if not line.endswith("/"))

    def test_prepares_then_publishes(self):
        self.write("sample-forms.php", "not committed")  # the tag counts, not the working files
        text = self.deploy("--build", "mkdir build && echo built > build/app.js")
        self.assertIn("Removed (1):\n  trunk/gone.php", text)
        self.assertIn("trunk/includes/a@2x.php", text)
        self.assertEqual(self.published("tags"), ["1.2.3/sample-forms.php"])  # nothing published yet

        self.assertIn("Published 1.2.4", self.deploy("--publish"))
        files = ["build/app.js", "includes/a@2x.php", "lib/x.o", "readme.txt", "sample-forms.php"]
        self.assertEqual(self.published("trunk"), files)
        self.assertEqual(self.published("tags/1.2.4"), files)
        self.assertEqual(self.published("tags/1.2.3"), ["sample-forms.php"])
        self.assertIn("1.2.4", run("svn", "cat", f"{self.url}/trunk/sample-forms.php"))
        self.assertEqual(run("svn", "cat", f"{self.url}/assets/icon.svg"), "old")
        self.refused("already on wordpress.org")

    def test_refuses_what_was_not_shown(self):
        self.refused("Nothing is prepared", "--publish")
        self.deploy()
        self.refused("isn't what was prepared", "--publish", version="1.2.5")
        self.write(".wp-agent/deploy/svn/trunk/extra.php", "x")
        self.refused("isn't what was prepared", "--publish")
        self.assertEqual(self.published("tags"), ["1.2.3/sample-forms.php"])

    def test_refuses_a_bad_tag(self):
        self.refused("Found no tags for 1.2.5", version="1.2.5")
        self.write("readme.txt", "Stable tag: 1.2.3\n")
        self.tag("v1.2.4")
        self.refused("readme.txt should say 1.2.4, but it says: 1.2.3")
        run("git", "push", "-q", "origin", ":refs/tags/v1.2.4")
        self.refused("isn't the same on GitHub")

    def check(self, *version, released=False, published=False):
        missing = urllib.error.HTTPError("x", 404, "", None, None)
        reply = {"return_value": {"html_url": "https://github.com/o/r/releases/x"}} if released else {"side_effect": missing}
        with mock.patch.object(sys, "argv", ["deploy.py", "--check", *version]), \
                mock.patch.dict("os.environ", GITHUB_REPOSITORY="o/r", BASE_BRANCH="main"), \
                mock.patch("deploy.found", return_value=published), mock.patch("deploy.github.api", **reply), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            deploy.main()
        return printed.getvalue()

    def test_check_before_the_release(self):
        """The version is merged, but has no tag. The working files and branch don't count."""
        self.write("sample-forms.php", MAIN.format("1.3.0"))
        self.write("readme.txt", "Stable tag: 1.3.0\n\n== Changelog ==\n\n= 1.3.0 =\n* New popup\n\n= 1.2.4 =\n* Old\n")
        self.write(".github/workflows/d.yml", "on: release\njobs: {x: {uses: 10up/action-wordpress-plugin-deploy}}")
        self.tag("temporary")
        run("git", "push", "-q", "origin", ":refs/tags/temporary")
        run("git", "tag", "-d", "temporary")
        commit = run("git", "rev-parse", "HEAD").strip()
        run("git", "checkout", "-q", "v1.2.4")
        text = self.check()
        for part in ("Version: 1.3.0\nOn wordpress.org: no\nGitHub release: no\n", "v1.3.0, new", "d.yml (looks like it publishes",
                     f'gh release create v1.3.0 --target {commit} --title "v1.3.0"'):
            self.assertIn(part, text)
        self.assertEqual(Path(".wp-agent/release-notes.md").read_text(), "* New popup\n")
        with self.assertRaisesRegex(SystemExit, "should say 1.4.0.*\n.*release/1.4.0 merged"):
            self.check("--version", "1.4.0")

    def test_check_after_the_release(self):
        text = self.check("--version", "1.2.4", released=True, published=True)
        for part in ("YES, already published", "GitHub release: https://", "v1.2.4, exists", "NONE: the changelog"):
            self.assertIn(part, text)
        self.assertNotIn("gh release create", text)

    def test_only_404_means_not_there(self):
        for code, expected in ((404, False), (503, None)):
            get = mock.Mock(side_effect=urllib.error.HTTPError("x", code, "", None, None))
            if expected is None:
                self.assertRaises(urllib.error.HTTPError, deploy.found, "x", get)
            else:
                self.assertFalse(deploy.found("x", get))

    def test_failed_build(self):
        self.refused("“echo oops && false” failed:\noops", "--build", "echo oops && false")

    def test_warnings(self):
        self.write("package.json", '{"scripts": {"build": "x"}}')
        self.write("tests/a.php", "x")
        self.write(".wordpress-org/icon.svg", "new")
        self.tag("v1.2.4")
        text = self.deploy()
        for part in ("nothing was built", "trunk/tests/a.php", "Changed (3):\n  assets/icon.svg"):
            self.assertIn(part, text)

    def test_without_a_saved_login(self):
        """A server that needs a password, like wordpress.org. Never prompts."""
        conf = self.folder / "svn" / "conf"
        (conf / "svnserve.conf").write_text("[general]\nanon-access = read\nauth-access = write\npassword-db = passwd\n")
        (conf / "passwd").write_text("[users]\nocto = local-test-only\n")
        port = 20000 + os.getpid() % 20000
        server = subprocess.Popen(["svnserve", "-d", "--foreground", "--listen-host", "127.0.0.1", "--listen-port", str(port),
                                   "-r", str(self.folder / "svn")])
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        time.sleep(1)
        self.url = f"svn://127.0.0.1:{port}/sample-forms"
        self.deploy()
        self.refused("SVN has no working login saved", "--publish")
        # The command it gives, run by the user with their password.
        run("svn", "commit", self.repo / ".wp-agent/deploy/svn", "-m", "Release 1.2.4", "--username", "octo",
            "--password", "local-test-only", "--no-auth-cache", "--non-interactive")
        self.assertIn("sample-forms.php", self.published("tags/1.2.4"))


if __name__ == "__main__":
    unittest.main()
