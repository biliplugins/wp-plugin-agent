import contextlib
import io
import json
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
import triage
from sources import wporg

CONFIG = config_file.load(FIXTURES / "wp-agent.yml")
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
            argv = ["triage.py", "--config", str(FIXTURES / "wp-agent.yml"), "--code",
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
        self.assertNotIn("agent:fix", built["body"])
        self.assertIn("agent:fix", self.build()["body"])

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


if __name__ == "__main__":
    unittest.main()
