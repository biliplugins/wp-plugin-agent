"""Ask a model whether each topic is a real bug in the plugin.

The model gets one prompt and no tools, so all it can do is answer. Its answer
is checked strictly: anything unexpected becomes needs_info, never genuine.

Try it locally without a key:
    python scripts/triage.py --config wp-plugin-agent.yml --code my-plugin/ \\
        --topics topics.json --out results.json --replies replies/
"""
import argparse
import json
import math
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import config as config_file
from github import warn

PROMPT = Path(__file__).resolve().parent.parent / "prompts" / "triage.md"
VERDICTS = ("genuine", "feature_request", "not_a_bug", "needs_info")
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "confidence": {"type": "number"},
        "summary": {"type": "string"},
        "reason": {"type": "string"},
        "suspected_files": {"type": "array", "items": {"type": "string"}},
        "security_sensitive": {"type": "boolean"},
    },
    "required": ["verdict", "confidence", "summary", "reason", "suspected_files", "security_sensitive"],
    "additionalProperties": False,
}

# --- Choosing which code to show the model -------------------------------

CODE_TYPES = {".php", ".js", ".jsx", ".ts", ".tsx"}
SKIP_DIRS = {"vendor", "node_modules", "tests", "test", "build", "dist", "languages"}
MAX_FILE = 12_000    # characters shown from one file
MAX_CODE = 60_000    # characters of code in one prompt
WINDOW = 20          # lines shown around each match in a long file


def read_code(root):
    """Return {relative path: text} for the plugin's own source files."""
    files = {}
    for folder, dirs, names in os.walk(root):  # does not follow linked folders
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in names:
            path = Path(folder, name)
            if path.suffix in CODE_TYPES and not path.is_symlink() and ".min." not in name:
                files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return dict(sorted(files.items()))


def pick_code(files, topic, main_file):
    """The main file plus the files that best match the report's words."""
    words = {w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", topic["title"] + " " + topic["body"])}
    lowered = {path: text.lower() for path, text in files.items()}
    scores = dict.fromkeys(files, 0.0)
    weights = {}
    for word in words:
        hits = [path for path, text in lowered.items() if word in text]
        if hits:
            # A word found in few files says more than one found everywhere.
            weights[word] = math.log(1 + len(files) / len(hits))
            for path in hits:
                scores[path] += weights[word]
    rare_words = sorted(weights, key=lambda word: (-weights[word], word))[:15]

    ranked = sorted((path for path in files if scores[path] or path == main_file),
                    key=lambda path: (path != main_file, -scores[path], path))
    picked, left = {}, MAX_CODE
    for path in ranked:
        text = excerpt(files[path], rare_words)[:left]
        if text:
            picked[path] = text
            left -= len(text)
    return picked


def excerpt(text, words):
    """The whole file if it is short, otherwise its top and the lines near matches."""
    if len(text) <= MAX_FILE:
        return text
    lines = text.splitlines()
    keep = set(range(min(WINDOW, len(lines))))
    for number, line in enumerate(lines):
        if any(word in line.lower() for word in words):
            keep.update(range(max(0, number - WINDOW), min(len(lines), number + WINDOW + 1)))
    output, previous = [], -1
    for number in sorted(keep):
        if number != previous + 1:
            output.append("[...]")
        output.append(lines[number])
        previous = number
    return "\n".join(output)[:MAX_FILE]


def build_prompt(topic, code):
    marker = secrets.token_hex(8)  # unguessable, so a report can't fake its own end
    parts = [f"=== {path} ===\n{text}" for path, text in code.items()]
    return (
        "Plugin code excerpts:\n\n" + "\n\n".join(parts)
        + f"\n\n--- BEGIN UNTRUSTED REPORT {marker} ---\n"
        + f"Title: {topic['title']}\n\n{topic['body']}\n"
        + f"--- END UNTRUSTED REPORT {marker} ---\n\n"
        + "Reply with only the JSON object."
    )


# --- Calling the model ----------------------------------------------------

RETRY_WAITS = (10, 30, 60)  # seconds before each new try
RETRY_BUDGET = 8 * 60       # stop retrying after this long, so the job's time limit isn't reached
STARTED = time.monotonic()


def ask_model(settings, key, prompt):
    system = PROMPT.read_text(encoding="utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "wp-plugin-agent"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if settings["provider"] == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers["anthropic-version"] = "2026-10-21"
        data = {
            "model": settings["model"], "max_tokens": 8000, "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
        }
    else:
        url = settings["base_url"].rstrip("/") + "/chat/completions"
        data = {
            "model": settings["model"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "triage", "strict": True, "schema": SCHEMA}},
        }
    request = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers)
    reply = json.loads(send(request))
    try:
        if settings["provider"] == "anthropic":
            return next(block["text"] for block in reply["content"] if block["type"] == "text")
        return reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, StopIteration):
        return ""  # no usable answer: parse_reply turns this into needs_info


def send(request):
    """Send the request. Try again if the provider is busy, slow or unreachable."""
    for wait in (*RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.read()
        except OSError as error:  # includes timeouts and HTTP errors
            code = getattr(error, "code", None)
            temporary = code is None or code == 429 or code >= 500
            if not temporary or wait is None or time.monotonic() - STARTED > RETRY_BUDGET:
                raise
            print(f"{error}. Trying again in {wait} seconds.", flush=True)
            time.sleep(wait)


# --- Checking the answer --------------------------------------------------

def parse_reply(reply, files, min_confidence):
    """Turn the model's raw reply into a result we can trust the shape of."""
    try:
        data = json.loads(reply)
        assert_valid(data)
    except (ValueError, TypeError, RecursionError):
        return result("needs_info", 0, "", "The triage model did not return a valid answer.")

    verdict, reason = data["verdict"], data["reason"][:1500]
    if verdict == "genuine" and data["confidence"] < min_confidence:
        verdict = "needs_info"
        reason = f"Looks like a bug, but confidence is below {min_confidence}. {reason}"
    if data["security_sensitive"]:
        # Issues can be public, so keep the analysis out of them (and out of artifacts).
        verdict = verdict if verdict == "genuine" else "needs_info"
        return result(verdict, data["confidence"], "", "", security=True)
    known = [path for path in data["suspected_files"] if path in files][:5]
    return result(verdict, data["confidence"], data["summary"][:500], reason, known)


def assert_valid(data):
    """Check SCHEMA by hand: providers differ in how strictly they enforce it."""
    ok = (
        isinstance(data, dict)
        and set(data) == set(SCHEMA["required"])
        and data["verdict"] in VERDICTS
        and type(data["confidence"]) in (int, float) and 0 <= data["confidence"] <= 1
        and isinstance(data["summary"], str)
        and isinstance(data["reason"], str)
        and isinstance(data["suspected_files"], list)
        and all(isinstance(path, str) for path in data["suspected_files"])
        and isinstance(data["security_sensitive"], bool)
    )
    if not ok:
        raise ValueError("reply does not match the schema")


def result(verdict, confidence, summary, reason, files=(), security=False):
    return {"verdict": verdict, "confidence": confidence, "summary": summary, "reason": reason,
            "suspected_files": list(files), "security_sensitive": security}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--code", required=True, help="the plugin's folder")
    parser.add_argument("--topics", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--replies", help="folder with ready answers (0.json for the first topic, and so on), "
                                          "used instead of calling a model")
    parser.add_argument("--dry-run", action="store_true", help="only show what would be sent")
    args = parser.parse_args()

    config = config_file.load(args.config)
    settings = config["triage"]
    key = os.environ.get("TRIAGE_API_KEY", "")
    if not key and not args.dry_run and not args.replies and settings["base_url"].startswith("https"):
        sys.exit("TRIAGE_API_KEY is not set")
    files = read_code(args.code)
    if config["plugin"]["main_file"] not in files:
        sys.exit(f"plugin.main_file not found: {config['plugin']['main_file']}")

    topics = json.loads(Path(args.topics).read_text(encoding="utf-8"))
    results = []
    for number, topic in enumerate(topics):
        code = pick_code(files, topic, config["plugin"]["main_file"])
        prompt = build_prompt(topic, code)
        if args.dry_run:
            print(f"{topic['url']}\n  {len(prompt)} characters, files: {', '.join(code)}")
            continue
        try:
            reply = (Path(args.replies, f"{number}.json").read_text(encoding="utf-8") if args.replies
                     else ask_model(settings, key, prompt))
        except (OSError, ValueError) as error:
            # The provider failed, not the report. With no issue filed, the next run retries.
            warn(f"Triage call failed for {topic['url']}: {error}")
            continue
        triage = parse_reply(reply, files, settings["min_confidence"])
        print(f"{triage['verdict']:<11} {triage['confidence']:.2f}  {topic['url']}")
        results.append({"topic": topic, "triage": triage})

    if args.dry_run:
        return
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    if topics and not results:
        sys.exit("Every triage call failed. Check the key, model and rate limits.")


if __name__ == "__main__":
    main()
