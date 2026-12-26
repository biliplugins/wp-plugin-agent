"""Small GitHub REST helper. Reads GITHUB_TOKEN and GITHUB_REPOSITORY."""
import json
import os
import secrets
import urllib.error
import urllib.request


def api(method, path, data=None):
    """Call /repos/{owner}/{repo}{path} and return the parsed reply."""
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    url = f"{base}/repos/{os.environ['GITHUB_REPOSITORY']}{path}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "wp-plugin-agent"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or "null")


def issues(state):
    """All issues that are "open" or, with "all", also the closed ones. Pull requests are left out."""
    found, page = [], 1
    while True:
        batch = api("GET", f"/issues?state={state}&per_page=100&page={page}")
        found += [issue for issue in batch if "pull_request" not in issue]
        if len(batch) < 100:
            return found
        page += 1


def issue_bodies():
    return [issue["body"] or "" for issue in issues("all")]


def ensure_label(name, color, description):
    try:
        api("POST", "/labels", {"name": name, "color": color, "description": description})
    except urllib.error.HTTPError as error:
        if error.code != 422:  # 422: it already exists
            raise


def set_output(name, value):
    """Pass a value to later workflow steps, or print it when run locally."""
    if not os.environ.get("GITHUB_OUTPUT"):
        print(f"{name}: {value}")
        return
    delimiter = secrets.token_hex(16)  # unguessable, so text can't add outputs of its own
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


def warn(message):
    """Show a warning on the workflow run page."""
    print("::warning::" + " ".join(str(message).split()))
