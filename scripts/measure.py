"""Compare this plugin before and after a change, on a local WordPress site. Used by the `test` skill.

  run.sh measure --wp "wp --path=/site" --base origin/main --page / --page "/wp-admin/admin.php?page=x"
  run.sh measure --wp "wp --path=/site" --base origin/main --script .wp-agent/test/change.php

"After" is the plugin as it is now, uncommitted changes included. "Before" is a temporary copy without them.
Loads each page with both, runs each script with both, and prints the differences. Pages are only read (GET), as
an administrator, and also as a visitor outside wp-admin. {xss} in a page tests if the page prints it unescaped.
Everything it adds to the site is removed at the end. --clean only removes what an interrupted run left.
"""
import argparse
import base64
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import ssl
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import config as config_file

VERSIONS = ("before", "after")
PROBE = "wp-plugin-agent-probe.php"
MARKER = ".wp-plugin-agent-copy"  # in the "before" copy, so that only our own folder is ever deleted
XSS = "\"'><wpagentxss>"
SLOW_QUERY_MS = 50

SITE_INFO = """
$users = get_users( array( 'role' => 'administrator', 'number' => 1, 'orderby' => 'ID' ) );
$user  = $users ? $users[0]->ID : 0;
wp_set_current_user( $user );
$until   = time() + HOUR_IN_SECONDS;
$session = WP_Session_Tokens::get_instance( $user )->create( $until );
$cookies = array();
foreach ( array( 'auth' => AUTH_COOKIE, 'secure_auth' => SECURE_AUTH_COOKIE, 'logged_in' => LOGGED_IN_COOKIE ) as $scheme => $name ) {
	$cookies[ $name ] = wp_generate_auth_cookie( $user, $until, $scheme, $session );
}
$_COOKIE[ LOGGED_IN_COOKIE ] = $cookies[ LOGGED_IN_COOKIE ];
$network = is_multisite() ? array_keys( (array) get_site_option( 'active_sitewide_plugins' ) ) : array();
echo "\\nWPAGENT" . wp_json_encode( array(
	'home' => home_url(), 'site' => site_url(), 'plugins' => WP_PLUGIN_DIR, 'mu' => WPMU_PLUGIN_DIR,
	'active' => array_merge( (array) get_option( 'active_plugins' ), $network ),
	'user' => $user, 'session' => $session, 'cookies' => $cookies, 'nonce' => wp_create_nonce( 'wp_rest' ),
) ) . "\\n";
"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def is_local(url):
    host = urllib.parse.urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith((".local", ".test", ".localhost"))


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def copy_before(plugin, copy, base):
    """Copy the plugin and undo the change in the copy. Files that git ignores, such as vendor, stay as they are."""
    copy.mkdir()
    (copy / MARKER).touch()
    shutil.copytree(plugin, copy, symlinks=True, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".git", "node_modules", ".wp-agent", ".claude"))
    root = Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    commit = git("merge-base", base, "HEAD").decode().strip()
    changed = git("diff", "--name-status", "--no-renames", "-z", commit).decode().split("\0")[:-1]
    new = git("ls-files", "--others", "--exclude-standard", "--full-name", "-z", str(root)).decode().split("\0")[:-1]
    for status, name in [*zip(changed[::2], changed[1::2]), *(("A", name) for name in new)]:
        if not (root / name).is_relative_to(plugin):
            continue
        target = copy / (root / name).relative_to(plugin)
        if status == "A":
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git("show", f"{commit}:{name}"))


class Site:
    made_folder = False

    def __init__(self, wp, main_file):
        self.wp = shlex.split(wp)
        result = subprocess.run([*self.wp, "eval", SITE_INFO], capture_output=True, text=True, timeout=120)
        line = re.search(r"^WPAGENT(.*)$", result.stdout, re.M)
        if not line:
            sys.exit(f"WP-CLI doesn't work on this site:\n{(result.stderr or result.stdout)[-1500:]}")
        self.info = json.loads(line[1])
        try:
            self.find_plugin(main_file)
        except BaseException:
            self.log_out()
            raise

    def find_plugin(self, main_file):
        if not is_local(self.info["site"]) or not is_local(self.info["home"]):
            sys.exit(f"{self.info['home']} ({self.info['site']}) is not a local site. Tests never run on a live site.")
        folder, main = Path(self.info["plugins"]), Path(main_file).resolve()
        self.plugin = next((p for p in self.info["active"] if (folder / p).resolve() == main), None)
        if not self.plugin or "/" not in self.plugin:
            sys.exit("This repo is not an active plugin on that site. Link its folder into wp-content/plugins and activate it.")
        name, file = self.plugin.split("/", 1)
        self.before = f"{name}-wp-agent-before/{file}"
        self.copy = folder / f"{name}-wp-agent-before"
        self.source = (folder / name).resolve()
        self.probe = Path(self.info["mu"]) / PROBE

    def log_out(self):
        code = f"WP_Session_Tokens::get_instance( {int(self.info['user'])} )->destroy( '{self.info['session']}' );"
        subprocess.run([*self.wp, "eval", code], capture_output=True, timeout=120)

    def add(self, base, log):
        self.token = secrets.token_hex(16)
        copy_before(self.source, self.copy, base)
        self.made_folder = not self.probe.parent.exists()
        self.probe.parent.mkdir(exist_ok=True)
        settings = {"token": self.token, "log": str(log), "plugin": self.plugin, "before": self.before,
                    "folders": {"before": str(self.copy.resolve()), "after": str(self.source)}}
        encoded = base64.b64encode(json.dumps(settings).encode()).decode()
        self.probe.write_text((Path(__file__).parent / "probe.php").read_text().replace("{{SETTINGS}}", encoded))

    def remove(self):
        self.probe.unlink(missing_ok=True)
        if self.made_folder and not any(self.probe.parent.iterdir()):
            self.probe.parent.rmdir()
        if (self.copy / MARKER).exists():
            shutil.rmtree(self.copy)
        elif self.copy.exists():
            sys.exit(f"{self.copy} already exists and isn't ours. Move it away first.")

    def load(self, page, version, admin, label):
        base = self.info["site"] if page.startswith("/wp-admin") else self.info["home"]
        url = base + page.replace("{xss}", urllib.parse.quote(XSS))
        headers = {"X-WP-Agent": json.dumps({"token": self.token, "version": version, "label": label})}
        if admin:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.info["cookies"].items())
            if "/wp-json" in page or "rest_route=" in page:
                headers["X-WP-Nonce"] = self.info["nonce"]
        context = ssl._create_unverified_context()  # a local site, often with its own certificate
        opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}),
                                             urllib.request.HTTPSHandler(context=context))
        try:
            with opener.open(urllib.request.Request(url, headers=headers), timeout=60) as answer:
                return answer.status, answer.read().decode(errors="replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode(errors="replace")
        except OSError as error:
            return 0, str(error)

    def run_script(self, script, version):
        env = {**os.environ, "WP_AGENT": json.dumps({"token": self.token, "version": version, "label": script})}
        try:
            result = subprocess.run([*self.wp, "eval-file", script], capture_output=True, text=True, env=env, timeout=240)
            return result.returncode, (result.stdout + result.stderr).strip()
        except subprocess.TimeoutExpired:
            return "timeout", "Stopped after 4 minutes: check for an endless loop, and for test data it left."


def problems(records):
    """{description: size} of everything worth reporting in one version's records of a page or script."""
    found = {}
    for record in records:
        if record["fatal"]:
            found["Fatal: " + record["fatal"].splitlines()[0]] = 1
        for error in record["errors"]:
            found["PHP message: " + error] = 1
        for key, query in dict(record["queries"] or {}).items():
            if query["slowest"] >= SLOW_QUERY_MS:
                found["Slow query: " + key] = 1
            if query["times"] >= 3:
                same = f"Same query, {query['same']} of them identical" if query["same"] > 1 else "Same query, other values"
                found[f"{same}: {key}"] = query["times"]
        calls = [call["call"] for call in record["http"]]
        for call in record["http"]:
            if call["waits"]:
                found["Waits for its own site: " + call["call"]] = 1
            if calls.count(call["call"]) > 1:
                found["Same remote call: " + call["call"]] = calls.count(call["call"])
        for hook, depth in dict(record["nested"] or {}).items():
            found["Hook fired inside itself: " + hook] = depth
    return found


def compare(records):
    """Lines about what is worse after the change, and a count of what was there before."""
    before, after = (problems(records[version]) for version in VERSIONS)
    # An endless loop is only a risk if the change adds one, so don't count WordPress's own nested hooks.
    old = [text for text in after if after[text] <= before.get(text, 0)]
    lines = [f"NEW  {text}" + (f" ({after[text]} times, was {before.get(text, 0)})" if after[text] > 1 else "")
             for text in after if text not in old]
    lines += [f"same as before  {text}" for text in old if not text.startswith("Hook")]
    lines += [f"gone  {text}" for text in before if text not in after and not text.startswith("Hook")]
    if not all(records.values()):
        return lines
    middle = {name: [statistics.median(r[name] for r in records[v]) for v in VERSIONS] for name in ("cpu", "memory")}
    for name, unit, least in (("cpu", "ms", 15), ("memory", "MB", 8)):
        was, now = middle[name]
        if (name == "memory" or len(records["after"]) >= 3) and now - was >= least and now >= was * 1.25:
            lines.append(f"NEW  More {name if name == 'memory' else 'CPU time'}: {was:.0f} {unit} before, {now:.0f} {unit} after")
    limit = records["after"][0]["limit"]
    if limit > 0 and middle["memory"][1] >= limit * 0.8:
        lines.append(f"NEAR THE LIMIT  Memory: {middle['memory'][1]:.0f} of {limit:.0f} MB")
    return lines


def measure(site, pages, scripts, runs, log):
    answers, outputs = {}, {}
    for page in pages:
        for admin in (True, False) if not page.startswith("/wp-admin") else (True,):
            label = f"{page} ({'admin' if admin else 'visitor'})"
            answers[label] = {version: [] for version in VERSIONS}
            for number in range(1 if "{xss}" in page else runs + 1):
                for version in VERSIONS:
                    warm_up = number == 0 and "{xss}" not in page
                    start = time.monotonic()
                    status, body = site.load(page, version, admin, "warm-up" if warm_up else label)
                    if not warm_up:
                        answers[label][version].append((status, (time.monotonic() - start) * 1000, "<wpagentxss>" in body))
                    if status == 0:
                        print(f"No answer from {label}, {version}: {body}")
                if status == 0:
                    break  # a page that hangs would hang every time
    for script in scripts:
        outputs[script] = {version: site.run_script(script, version) for version in VERSIONS}

    lines = log.read_text().splitlines() if log.exists() else []
    every = [json.loads(line) for line in lines]
    for label in [*answers, *outputs]:
        records = {v: [r for r in every if r["label"] == label and r["version"] == v] for v in VERSIONS}
        print(f"\n## {label}")
        for version in VERSIONS:
            some = records[version]
            numbers = "no measurements (a page cache, or it stopped too early)"
            if some:
                cpu, memory, count = (statistics.median(r[k] for r in some) for k in ("cpu", "memory", "count"))
                numbers = f"CPU {cpu:.0f} ms, memory {memory:.0f} MB, {count:.0f} queries"
            if label in answers:
                got = answers[label][version]
                codes = "/".join(str(code) for code in sorted({status for status, _, _ in got}))
                raw = ", UNESCAPED {xss}" if any(unescaped for _, _, unescaped in got) else ""
                wall = statistics.median([ms for _, ms, _ in got] or [0])
                print(f"{version}: HTTP {codes}{raw}, {wall:.0f} ms, {numbers}")
            else:
                code, text = outputs[label][version]
                print(f"{version}: exit code {code}, {numbers}\n" + "\n".join("  " + t for t in text[-3000:].splitlines()))
        print("\n".join(compare(records)) or "Nothing to report")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=".github/wp-plugin-agent.yml")
    parser.add_argument("--wp", required=True, help="the WP-CLI command for the local site")
    parser.add_argument("--base", required=True, help="the branch to compare with, such as origin/main")
    parser.add_argument("--page", action="append", default=[])
    parser.add_argument("--script", action="append", default=[])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()
    if any(not page.startswith("/") for page in args.page):
        sys.exit("Give pages as a path, such as /sample-page/")

    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, lambda *_: sys.exit("Stopped"))
    log = Path(".wp-agent/test/measurements.jsonl").resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    log.unlink(missing_ok=True)
    site = Site(args.wp, config_file.load(args.config)["plugin"]["main_file"])
    try:
        site.remove()  # left by an interrupted run
        if not args.clean:
            site.add(args.base, log)
            measure(site, args.page, args.script, args.runs, log)
    finally:
        site.log_out()
        site.remove()
    print("\nThe site is clean again.")


if __name__ == "__main__":
    main()
