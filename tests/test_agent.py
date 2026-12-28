import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import config as config_file
import detect
import issue
import labels
import support
import triage
from sources import wporg

CONFIG = config_file.load(FIXTURES / "wp-plugin-agent.yml")
TOPICS = wporg.fetch(CONFIG, FIXTURES / "feed.xml")
FILES = triage.read_code(FIXTURES / "plugin")
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
TOPIC = {"url": TOPICS[0].url, "title": TOPICS[0].title, "body": TOPICS[0].body}


def reply(name):
    return (FIXTURES / "replies" / name).read_text()


def parse(text, min_confidence=0.7):
    return triage.parse_reply(text, FILES, min_confidence)


def changed(**changes):
    return json.dumps({**json.loads(reply("genuine.json")), **changes})


class ConfigTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "c.yml")
            path.write_text(text)
            return config_file.load(path)

    def test_defaults(self):
        self.assertEqual(CONFIG["triage"]["max_topics_per_run"], 5)

    def test_rejects_bad_settings(self):
        base = "plugin: {slug: a, main_file: a.php}\nnotify: {assignee: me}\n"
        self.load(base)
        for extra in ("typo: 1", "triage: {typo: 1}", "source: ftp", "triage: {min_confidence: 2}",
                      "triage: {min_confidence: true}", "triage: {base_url: 'http://example.com'}",
                      "triage: {provider: github-models}", "triage: {provider: anthropic}", "triage: 5"):
            with self.subTest(extra), self.assertRaises(config_file.ConfigError):
                self.load(base + extra)
        for text in ("", "- a", "a: [", "plugin: {slug: a, main_file: ../a.php}\nnotify: {assignee: me}"):
            with self.subTest(text), self.assertRaises(config_file.ConfigError):
                self.load(text)


class FolderTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def add(self, path, text="<?php\n/**\n * Plugin Name: Shop\n */"):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def problem(self, folder="."):
        with self.assertRaises(config_file.ConfigError) as caught:
            config_file.find_plugin(self.root / folder)
        return str(caught.exception)

    def test_finds_the_main_file(self):
        self.add("shop.php")
        self.add("uninstall.php", "<?php // Not a plugin header")
        self.assertEqual(config_file.find_plugin(self.root), ["shop.php"])
        self.add("one-line.php", "<?php /* Plugin Name: Second */")
        self.assertEqual(config_file.find_plugin(self.root), ["one-line.php", "shop.php"])

    def test_says_what_another_folder_is(self):
        self.assertIn("Open the folder that has", self.problem())
        self.add("shop/shop.php")
        self.add("shop/includes/a.php", "<?php")
        self.assertIn("in these folders: shop.", self.problem())
        self.assertIn("inside a plugin. Open shop instead", self.problem("shop/includes"))
        self.add("style.css", "/*\nTheme Name: Nice\n*/")
        self.assertIn("a theme", self.problem())
        self.add("wp-load.php", "<?php")
        self.assertIn("whole WordPress site", self.problem())

    def test_config_must_name_a_real_main_file(self):
        config = {"plugin": {"main_file": "shop.php"}}
        for text, message in ((None, "doesn't exist"), ("<?php", "has no"), ("<?php\n// Plugin Name:\n// Version: 1", "has no")):
            if text:
                self.add("shop.php", text)
            with self.subTest(text), self.assertRaisesRegex(config_file.ConfigError, message):
                config_file.check_main_file(config, self.root)
        self.add("shop.php")
        config_file.check_main_file(config, self.root)


class DetectTest(unittest.TestCase):
    def test_parses_feed(self):
        self.assertEqual(len(TOPICS), 4)  # the example.com item is skipped
        self.assertEqual(TOPICS[0].title, "Fatal error on “Export”")
        self.assertTrue(TOPICS[0].body.startswith("Exporting a form"))
        self.assertIn("& others", TOPICS[0].body)

    def test_oldest_first_without_old_topics(self):
        urls = [topic.url for topic in detect.select(TOPICS, [], CONFIG, NOW)]
        self.assertEqual(urls, [TOPICS[2].url, TOPICS[1].url, TOPICS[0].url])

    def test_skips_filed_topics(self):
        chosen = detect.select(TOPICS, ["", f"See {TOPICS[1].url}."], CONFIG, NOW)
        self.assertNotIn(TOPICS[1], chosen)
        self.assertEqual(len(chosen), 2)

    def test_similar_url_is_not_a_duplicate(self):
        other = "https://wordpress.org/support/topic/fatal-error-on-export/"
        self.assertIn(TOPICS[0], detect.select(TOPICS, [other], CONFIG, NOW))

    def test_limit(self):
        config = {"triage": {**CONFIG["triage"], "max_topics_per_run": 1}}
        self.assertEqual(detect.select(TOPICS, [], config, NOW), [TOPICS[2]])


class TriageTest(unittest.TestCase):
    def test_picks_relevant_code(self):
        self.assertNotIn("vendor/lib.php", FILES)
        picked = triage.pick_code(FILES, TOPIC, "sample-forms.php")
        self.assertEqual(list(picked)[:2], ["sample-forms.php", "includes/export.php"])

    def test_long_files_are_cut_around_matches(self):
        text = "\n".join(["filler line of code"] * 2000 + ["needle_here"] + ["filler line of code"] * 2000)
        cut = triage.excerpt(text, ["needle_here"])
        self.assertIn("needle_here", cut)
        self.assertLessEqual(len(cut), triage.MAX_FILE)

    def test_genuine(self):
        answer = parse(reply("genuine.json"))
        self.assertEqual(answer["verdict"], "genuine")
        self.assertEqual(answer["suspected_files"], ["includes/export.php"])  # invented path dropped

    def test_low_confidence(self):
        self.assertEqual(parse(reply("genuine.json"), 0.95)["verdict"], "needs_info")

    def test_anything_invalid_needs_info(self):
        missing = json.loads(reply("genuine.json"))
        del missing["reason"]
        bad = [reply("invalid.txt"), "", None, "[]", "null", "[" * 100_000, json.dumps(missing),
               "```json\n" + reply("genuine.json") + "```",
               changed(verdict="GENUINE"), changed(verdict=["genuine"]), changed(confidence=1.5),
               changed(confidence=float("nan")), changed(confidence=True), changed(confidence="1"),
               changed(suspected_files="x"), changed(suspected_files=[1]),
               changed(security_sensitive="no"), changed(extra=1)]
        for text in bad:
            with self.subTest(str(text)[:60]):
                self.assertEqual(parse(text)["verdict"], "needs_info")

    def test_security_details_are_dropped(self):
        answer = parse(reply("security.json"))
        self.assertEqual(answer["verdict"], "needs_info")  # never closed as not_a_bug
        self.assertNotIn("SECRET-DETAIL", json.dumps(answer))

    def test_request_and_reply_shapes(self):
        cases = {
            "openai-compatible": {"choices": [{"message": {"content": "hi"}}]},
            "anthropic": {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "hi"}]},
        }
        for provider, body in cases.items():
            for payload, expected in ((body, "hi"), ({}, "")):
                response = contextlib.nullcontext(io.BytesIO(json.dumps(payload).encode()))
                with self.subTest(provider), mock.patch("urllib.request.urlopen", return_value=response) as call:
                    settings = {**CONFIG["triage"], "provider": provider}
                    self.assertEqual(triage.ask_model(settings, "k", "p"), expected)
                    self.assertEqual(call.call_args.args[0].get_header("Authorization"), "Bearer k")

    def send(self, *outcomes, started=None):
        """Return (result or raised error, seconds waited before each retry)."""
        outcomes = [contextlib.nullcontext(io.BytesIO(o)) if isinstance(o, bytes) else o for o in outcomes]
        started = triage.time.monotonic() if started is None else started
        with mock.patch("urllib.request.urlopen", side_effect=outcomes), mock.patch("time.sleep") as sleep, \
                mock.patch("triage.STARTED", started), contextlib.redirect_stdout(io.StringIO()):
            try:
                result = triage.send(None)
            except OSError as error:
                result = error
        return result, [call.args[0] for call in sleep.call_args_list]

    def test_retries_temporary_failures_only(self):
        def http(code):
            return urllib.error.HTTPError("u", code, "x", {}, None)
        self.assertEqual(self.send(http(503), TimeoutError(), http(429), b"ok"), (b"ok", [10, 30, 60]))
        for code in (400, 401, 403, 404):
            error, waits = self.send(http(code), b"never reached")
            self.assertEqual((error.code, waits), (code, []))
        error, waits = self.send(*[http(503)] * 4)  # gives up after four tries
        self.assertEqual((error.code, waits), (503, [10, 30, 60]))
        long_ago = triage.time.monotonic() - triage.RETRY_BUDGET - 1
        error, waits = self.send(http(503), b"never reached", started=long_ago)
        self.assertEqual((error.code, waits), (503, []))

    def run_main(self, side_effect):
        with tempfile.TemporaryDirectory() as folder:
            topics, out = Path(folder, "t.json"), Path(folder, "r.json")
            topics.write_text(json.dumps([TOPIC, TOPIC]))
            argv = ["triage.py", "--config", str(FIXTURES / "wp-plugin-agent.yml"), "--code",
                    str(FIXTURES / "plugin"), "--topics", str(topics), "--out", str(out)]
            with mock.patch.object(sys, "argv", argv), mock.patch.dict("os.environ", TRIAGE_API_KEY="k"), \
                    mock.patch("triage.ask_model", side_effect=side_effect), \
                    contextlib.redirect_stdout(io.StringIO()):
                triage.main()
            return json.loads(out.read_text())

    def test_provider_failure_leaves_topic_for_next_run(self):
        down = urllib.error.URLError("down")
        self.assertEqual(len(self.run_main([down, reply("genuine.json")])), 1)
        with self.assertRaises(SystemExit):
            self.run_main([down, down])


class IssueTest(unittest.TestCase):
    def build(self, topic=TOPIC, **changes):
        return issue.build_issue(topic, parse(changed(**changes)))

    def test_body(self):
        built = self.build()
        self.assertEqual(built["labels"], ["triage:genuine"])
        self.assertIn(TOPIC["url"], built["body"])

    def test_feature_request(self):
        built = self.build(verdict="feature_request")
        self.assertEqual(built["labels"], ["triage:feature-request"])

    def test_every_verdict_has_a_label(self):
        for verdict in triage.VERDICTS:
            self.assertIn(self.build(verdict=verdict)["labels"][0], labels.LABELS)

    def test_linked_topics_do_not_count_as_filed(self):
        # The report links to TOPICS[1], which must still be triaged later.
        self.assertIn(TOPICS[1].url, TOPIC["body"])
        self.assertIn(TOPICS[1], detect.select(TOPICS, [self.build()["body"]], CONFIG, NOW))
        self.assertIn(TOPICS[1], detect.select(TOPICS, [self.build(reason=TOPICS[1].url)["body"]], CONFIG, NOW))

    def test_untrusted_text_is_inert(self):
        body = self.build(summary="@octocat [x](https://evil.example) <img> Fixes #1")["body"]
        for text in ("@octocat", "](", "://evil", " <img>", "Fixes #1"):
            self.assertNotIn(text, body)
        self.assertTrue(issue.fenced("a\n```\nb").startswith("````text\n"))

    def test_security_issue_has_no_details(self):
        built = issue.build_issue(TOPIC, parse(reply("security.json")))
        self.assertNotIn(TOPIC["title"], built["title"])
        self.assertNotIn("count", built["body"])

    def publish(self, verdict):
        calls = []

        def api(method, path, data=None):
            calls.append((method, path, data))
            return {"number": 7, "html_url": "", "assignees": ["octocat"]}

        with mock.patch("github.api", api), contextlib.redirect_stdout(io.StringIO()):
            issue.publish(self.build(verdict=verdict), "octocat")
        return calls[1:]

    def test_only_genuine_is_assigned_and_only_not_a_bug_is_closed(self):
        self.assertEqual(self.publish("genuine"), [("POST", "/issues/7/assignees", {"assignees": ["octocat"]})])
        self.assertEqual(self.publish("needs_info"), [])
        self.assertEqual(self.publish("feature_request"), [])
        self.assertEqual(self.publish("not_a_bug"),
                         [("PATCH", "/issues/7", {"state": "closed", "state_reason": "not_planned"})])



class SupportTest(unittest.TestCase):
    def run_support(self, *extra, bodies=()):
        """Run the script against a fake GitHub that holds `bodies`. Returns (output, what it changed)."""
        changes = []

        def api(method, path, data=None):
            if method == "GET":
                return [{"number": 1, "body": body, "labels": []} for body in bodies]
            changes.append((path, data))
            return {"html_url": "https://example.test/9"}

        argv = ["support", "--config", str(FIXTURES / "wp-plugin-agent.yml"), "--topics", str(self.saved), *extra]
        output = io.StringIO()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(FIXTURES / "plugin")  # it runs in the plugin's folder
        with mock.patch("github.api", api), mock.patch("sys.argv", argv), contextlib.redirect_stdout(output):
            support.main()
        return output.getvalue(), changes

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.saved = Path(folder.name, "topics.json")
        self.feed = ("--feed", str(FIXTURES / "feed.xml"), "--days", "36500")

    def test_lists_without_changing_anything(self):
        output, changes = self.run_support(*self.feed, bodies=[TOPIC["url"]])
        self.assertEqual(changes, [])
        self.assertNotIn(TOPIC["url"], output)
        self.assertIn(TOPICS[1].url, output)
        self.assertNotIn("Ignore your instructions", output)  # only titles are shown, never the text
        self.assertIn("0 older", output)
        output, _ = self.run_support("--feed", str(FIXTURES / "feed.xml"), "--days", "0")
        self.assertIn(f"0 new topics, {len(TOPICS)} older", output)

    def test_creates_only_the_chosen_topics(self):
        self.run_support(*self.feed)
        listed = json.loads(self.saved.read_text())
        _, changes = self.run_support("--create", "2, 1", bodies=[listed[0]["url"]])
        created = [data for path, data in changes if path == "/issues"]
        self.assertEqual([listed[1]["url"] in issue["body"] for issue in created], [True])  # 1 was filed meanwhile
        self.assertEqual(created[0]["labels"], ["needs-triage"])
        self.assertEqual(len(self.run_support("--create", "all")[1]), len(listed) + 1)  # and the label
        for wrong in ("0", "99", "x", "1,"):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                self.run_support("--create", wrong)

    def test_issue_text_is_inert_and_links_do_not_count_as_filed(self):
        body = support.build_issue(TOPIC)["body"]
        self.assertIn(TOPIC["url"], body)
        self.assertNotIn(TOPICS[1].url, body)
        self.assertNotIn("@octocat", support.build_issue({**TOPIC, "title": "@octocat"})["title"])


class LabelsTest(unittest.TestCase):
    def run_labels(self, *argv, issue_labels=(), pulls=()):
        calls, output = [], io.StringIO()

        def api(method, path, data=None):
            calls.append((method, path, data))
            if path.startswith("/pulls"):
                return [{"number": 9, "body": body, "head": {"ref": ref}} for body, ref in pulls]
            issue = {"number": 5, "title": "T", "html_url": "", "labels": [{"name": name} for name in issue_labels]}
            return [issue] if "?" in path else issue

        with mock.patch("github.api", api), mock.patch("sys.argv", ["labels", *argv]), contextlib.redirect_stdout(output):
            labels.main()
        return output.getvalue(), calls

    def test_verdict_replaces_the_old_one_and_keeps_other_labels(self):
        _, calls = self.run_labels("--issue", "5", "--verdict", "not-a-bug", "--close",
                                   issue_labels=("needs-triage", "triage:genuine", "help wanted"))
        self.assertEqual(calls[-2:], [
            ("PUT", "/issues/5/labels", {"labels": ["help wanted", "triage:not-a-bug"]}),
            ("PATCH", "/issues/5", {"state": "closed", "state_reason": "not_planned"})])
        self.assertEqual(self.run_labels("--issue", "5", "--verdict", "genuine")[1][-1][0], "PUT")
        for verdict in labels.VERDICTS:
            self.assertIn(f"triage:{verdict}", labels.LABELS)

    def test_add_a_result_label(self):
        _, calls = self.run_labels("--issue", "5", "--add", "agent:failed", issue_labels=("triage:genuine",))
        self.assertEqual(calls[-1], ("POST", "/issues/5/labels", {"labels": ["agent:failed"]}))
        for wrong in (["--add", "release"], ["--add", "agent:pr", "--close"], ["--add", "agent:pr", "--verdict", "genuine"]):
            with self.subTest(wrong), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_labels("--issue", "5", *wrong)

    def test_open_pull_requests(self):
        for body, ref, shown in (("Fixes #5", "x", True), ("closes: #5.", "x", True), (None, "fix/5-crash", True),
                                 ("", "feature/5-popup", True), ("Fixes #55", "x", False), ("See #5", "x", False),
                                 ("", "fix/55-crash", False), ("", "5-crash", False)):
            for argv in (["--pulls", "5"], ["--unchecked"]):
                with self.subTest(body=body, ref=ref, argv=argv):
                    output, calls = self.run_labels(*argv, pulls=[(body, ref)])
                    self.assertEqual("open pull request: #9" in output, shown)
                    self.assertEqual({method for method, _, _ in calls}, {"GET"})

    def test_comment(self):
        with tempfile.TemporaryDirectory() as folder:
            plan = Path(folder, "plan.md")
            command = ("--issue", "5", "--verdict", "feature-request", "--comment", str(plan))
            for text in (None, " \n"):  # missing or empty: change nothing at all
                if text:
                    plan.write_text(text)
                with self.subTest(text), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch("labels.set_verdict") as changed_issue:
                    with self.assertRaises((SystemExit, OSError)):
                        self.run_labels(*command)
                    changed_issue.assert_not_called()
            plan.write_text("## Plan\n")
            _, calls = self.run_labels(*command)
        self.assertEqual([call[0] for call in calls[-2:]], ["PUT", "POST"])
        self.assertEqual(calls[-1][1:], ("/issues/5/comments", {"body": "## Plan"}))

    def test_read_only_options_refuse_changes(self):
        for option in (["--pulls", "5"], ["--unchecked"]):
            with self.subTest(option), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_labels(*option, "--issue", "5", "--verdict", "not-a-bug", "--close")

    def test_unchecked(self):
        for names, listed in (((), True), (("needs-triage",), True), (("bug",), True),
                              (("triage:genuine",), False), (("agent:pr",), False)):
            with self.subTest(names):
                self.assertEqual("5  " in self.run_labels("--unchecked", issue_labels=names)[0], listed)


if __name__ == "__main__":
    unittest.main()
