import contextlib
import copy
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

import announce
import config as config_file
import release

CONFIG = config_file.load(FIXTURES / "wp-plugin-agent.yml")
README = "=== Sample ===\nStable tag: 1.2.3\n\n== Changelog ==\n\n= 1.2.3 =\n* Old entry\n"


def pull(number, title, body="", merged="2026-12-20", base="main"):
    return {"number": number, "title": title, "body": body, "merged_at": merged, "base": {"ref": base}}


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True)
    return done.stdout.strip()


class TextTest(unittest.TestCase):
    def test_bump(self):
        for version, part, expected in (("1.2.3", "patch", "1.2.4"), ("1.2.9", "patch", "1.2.10"),
                                        ("1.2", "patch", "1.2.1"), ("1.2.3", "minor", "1.3.0"),
                                        ("1.2.3", "major", "2.0.0")):
            self.assertEqual(release.bump(version, part), expected)
        for version in ("1", "1.2.3.4", "1.2-beta", "trunk", ""):
            with self.subTest(version), self.assertRaises(release.ReleaseError):
                release.bump(version, "patch")

    def test_changelog_goes_on_top(self):
        text = release.add_changelog(README, "1.2.4", ["New"])
        self.assertIn("== Changelog ==\n\n= 1.2.4 =\n* New\n\n= 1.2.3 =\n* Old entry\n", text)

    def test_changelog_without_a_section(self):
        self.assertTrue(release.add_changelog("Hi", "1.2.4", ["New"]).endswith("== Changelog ==\n\n= 1.2.4 =\n* New\n"))

    def test_windows_line_endings(self):
        text = release.add_changelog(README.replace("\n", "\r\n"), "1.2.4", ["New"])
        self.assertNotIn("\n", text.replace("\r\n", ""))

    def test_titles_stay_on_one_plain_line(self):
        line = release.changelog_line(pull(1, "== Changelog ==\n* @octocat [x](https://evil.example) #3"))
        for part in ("\n", "@", "#", "[", "://"):
            self.assertNotIn(part, line)
        self.assertFalse(line.startswith("="))
        self.assertEqual(release.changelog_line(pull(7, "###")), "Pull request 7")

    def test_linked_issues(self):
        prs = [pull(1, "", "Fixes #5\nresolves: #9"), pull(2, "", "See #7, fixes #\u200b8, prefix #6"), pull(3, "", None)]
        self.assertEqual(release.linked_issues(prs), [5, 9])


class ReleaseTest(unittest.TestCase):
    """Releases a real git repo to a local folder that stands in for GitHub."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.repo, self.remote = self.folder / "plugin", self.folder / "remote.git"
        shutil.copytree(FIXTURES / "plugin", self.repo)
        self.write("readme.txt", README)
        self.write("includes/version.php", "<?php\ndefine( 'SAMPLE_VERSION', '1.2.3' );\n")
        git(self.folder, "init", "-q", "--bare", str(self.remote))
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        self.commit("start")
        git(self.repo, "tag", "v1.2.3")
        self.config = copy.deepcopy(CONFIG)
        self.config["plugin"]["version_constant"] = "SAMPLE_VERSION"
        self.pulls = {}  # commit -> PRs
        self.calls = []

    def write(self, path, text):
        (self.repo / path).write_text(text)

    def commit(self, message, *prs):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        if prs:
            self.pulls[git(self.repo, "rev-parse", "HEAD")] = list(prs)

    def api(self, method, path, data=None):
        self.calls.append((method, path, data))
        return self.pulls.get(path.split("/")[2], []) if path.endswith("/pulls") else {}

    def release(self, *extra, event=None, api=None):
        """Run release.py. Returns its outputs."""
        output, event_file = self.folder / "out", self.folder / "event.json"
        output.write_text("")
        event_file.write_text(json.dumps(event or {}))
        argv = ["release.py", "--config", "x", "--repo", str(self.repo), "--event", str(event_file), *extra]
        with mock.patch.object(sys, "argv", argv), mock.patch("config.load", return_value=self.config), \
                mock.patch.dict("os.environ", BASE_BRANCH="main", GITHUB_OUTPUT=str(output), GITHUB_ACTIONS="true"), \
                mock.patch("github.api", api or self.api), \
                contextlib.redirect_stdout(io.StringIO()) as self.printed:
            release.main()
        lines = output.read_text().splitlines()  # name<<delimiter, value, delimiter
        return {name.split("<<")[0]: value for name, value in zip(lines[0::3], lines[1::3])}

    def remote_refs(self):
        return git(self.remote, "for-each-ref", "--format=%(refname)").split()

    def assert_refused(self, text, **options):
        before = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(SystemExit) as error:
            self.release(**options)
        self.assertIn(text, str(error.exception))
        self.assertEqual(self.remote_refs(), [])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)

    def test_release(self):
        self.commit("one", pull(10, "Fix crash", "Fixes #5"))
        self.commit("two", pull(11, "Add filter"), pull(12, "Other branch", base="dev"), pull(13, "Open", merged=None))
        self.commit("two again", pull(11, "Add filter"))
        outputs = self.release()
        self.assertEqual(outputs, {"version": "1.2.4", "slug": "sample-forms", "deploy": "true", "issues": "[5]"})
        self.assertEqual(self.remote_refs(), ["refs/heads/main", "refs/tags/v1.2.4"])
        self.assertEqual(git(self.remote, "rev-parse", "main"), git(self.remote, "rev-parse", "v1.2.4"))
        self.assertIn(" * Version: 1.2.4\n", git(self.remote, "show", "main:sample-forms.php"))
        self.assertIn("'SAMPLE_VERSION', '1.2.4' )", git(self.remote, "show", "main:includes/version.php"))
        readme = git(self.remote, "show", "main:readme.txt")
        self.assertIn("Stable tag: 1.2.4\n", readme)
        self.assertIn("= 1.2.4 =\n* Fix crash\n* Add filter\n\n= 1.2.3 =", readme)
        self.assertEqual(self.calls[-1][1:], ("/releases", {"tag_name": "v1.2.4", "name": "1.2.4",
                                                            "body": "* Fix crash\n* Add filter"}))

    def test_running_twice_does_not_release_twice(self):
        self.commit("one", pull(10, "Fix crash"))
        self.release()
        with self.assertRaises(SystemExit) as error:
            self.release()
        self.assertIn("nothing to release", str(error.exception))
        self.assertNotIn("refs/tags/v1.2.5", self.remote_refs())

    def test_dry_run_changes_nothing(self):
        self.commit("one", pull(10, "Fix crash"))
        self.assertEqual(self.release("--dry-run"), {})
        self.assertIn("+Stable tag: 1.2.4", self.printed.getvalue())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.remote_refs(), [])

    def test_lists_workflows_a_local_release_starts(self):
        folder = self.folder / "w"
        flows = folder / ".github" / "workflows"
        flows.mkdir(parents=True)
        for name, text in {
            "a-deploy.yml": "on:\n  release: {types: [published]}\njobs: {x: {uses: 10up/action-wordpress-plugin-deploy@stable}}",
            "b-tag.yaml": "on: {push: {tags: ['v*']}}",
            "c-list.yml": "on: [push, pull_request]",
            "d-text.yml": "on: create",
            "e-broken.yml": "on: [",
            "f-branch.yml": "on: {push: {branches: [main]}}",
            "g-manual.yml": "on: workflow_dispatch",
        }.items():
            (flows / name).write_text(text)
        self.assertEqual(release.started_workflows(folder), [
            "a-deploy.yml (looks like it publishes to wordpress.org)", "b-tag.yaml", "c-list.yml", "d-text.yml", "e-broken.yml"])
        self.assertEqual(release.started_workflows(self.folder / "none"), [])

    def test_first_release_without_a_tag(self):
        git(self.repo, "tag", "-d", "v1.2.3")
        self.assert_refused("no tag for the current version")
        outputs = self.release(event={"pull_request": pull(10, "Fix crash", "Fixes #5")})
        self.assertEqual(outputs["issues"], "[5]")

    def test_refuses_when_versions_disagree(self):
        self.write("readme.txt", README.replace("1.2.3\n\n", "trunk\n\n"))
        self.commit("one", pull(10, "Fix crash"))
        self.assert_refused("readme.txt should state version 1.2.3")

    def test_refuses_an_existing_tag(self):
        self.commit("one", pull(10, "Fix crash"))
        git(self.repo, "tag", "1.2.4")
        self.assert_refused("already tagged")

    def test_refuses_a_missing_constant(self):
        self.config["plugin"]["version_constant"] = "NOT_THERE"
        self.commit("one", pull(10, "Fix crash"))
        self.assert_refused("NOT_THERE was not found")

    def test_readme_is_optional_without_deploy(self):
        (self.repo / "readme.txt").unlink()
        self.commit("one", pull(10, "Fix crash"))
        self.assert_refused("readme.txt is missing")
        self.config["release"]["wporg_deploy"] = False
        self.assertEqual(self.release()["deploy"], "false")

    def test_rejected_push_leaves_nothing_behind(self):
        hook = self.remote / "hooks" / "update"  # like branch protection: only main is refused
        hook.write_text('#!/bin/sh\n[ "$1" != refs/heads/main ]\n')
        hook.chmod(0o755)
        self.commit("one", pull(10, "Fix crash"))
        with self.assertRaises(SystemExit) as error:
            self.release()
        self.assertIn("If it is protected", str(error.exception))
        self.assertEqual(self.remote_refs(), [])  # no tag either

    def test_github_release_failure_still_deploys(self):
        self.commit("one", pull(10, "Fix crash"))

        def api(method, path, data=None):
            if path == "/releases":
                raise urllib.error.HTTPError("", 500, "", {}, None)
            return self.api(method, path, data)

        self.assertEqual(self.release(api=api)["version"], "1.2.4")


class AnnounceTest(unittest.TestCase):
    def run_main(self, issues):
        calls = []

        def api(method, path, data=None):
            calls.append((method, path, data))
            number = int(path.split("/")[2])
            if number not in issues:
                raise urllib.error.HTTPError("", 404, "", {}, None)
            return issues[number]

        argv = ["announce.py", "--version", "1.2.4", "--issues", "[1, 2, 3, 4]"]
        with mock.patch.object(sys, "argv", argv), mock.patch("github.api", api), \
                contextlib.redirect_stdout(io.StringIO()):
            announce.main()
        return [call for call in calls if call[0] != "GET"]

    def test_comments_and_closes(self):
        topic = "https://wordpress.org/support/topic/crash/"
        calls = self.run_main({2: {"body": f"Forum topic: {topic}\n", "state": "closed"},  # 1 was deleted
                               3: {"body": None, "state": "open"},
                               4: {"body": "", "state": "open", "pull_request": {}}})
        self.assertEqual([call[:2] for call in calls], [
            ("POST", "/issues/2/comments"), ("POST", "/issues/3/comments"), ("PATCH", "/issues/3")])
        self.assertIn(topic, calls[0][2]["body"])
        self.assertEqual(calls[1][2]["body"], "Released in 1.2.4.")


if __name__ == "__main__":
    unittest.main()
