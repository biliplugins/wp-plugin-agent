"""Load and validate a plugin's .github/wp-plugin-agent.yml. Run this file with a path to check one."""
import copy
import re
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import yaml

from sources import SOURCE_NAMES

PROVIDERS = ("openai-compatible", "anthropic")

# Every allowed key, with its default. None means "optional, no default".
DEFAULTS = {
    "plugin": {"slug": None, "main_file": None, "version_constant": None},
    "source": "wporg",
    "notify": {"assignee": None},
    "triage": {
        "provider": "openai-compatible",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-3.8-flash",
        "min_confidence": 0.7,
        "max_topics_per_run": 5,
        "max_topic_age_days": 7,
    },
    "fix": {"max_turns": 30, "checks": []},
    "release": {"bump": "patch", "wporg_deploy": True, "build": []},
}


class ConfigError(Exception):
    pass


def load(path):
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} not found. In Claude Code, run /wp-plugin-agent:setup to create it.") from None
    except yaml.YAMLError as error:
        raise ConfigError(f"{path} is not valid YAML: {error}") from None
    config = _merge(raw)
    _validate(config, raw)
    return config


def _merge(raw):
    if not isinstance(raw, dict):
        raise ConfigError("config must be a YAML mapping")
    config = copy.deepcopy(DEFAULTS)
    for key, value in raw.items():
        if key not in config:
            raise ConfigError(f"unknown setting: {key}")
        if not isinstance(config[key], dict):
            config[key] = value
            continue
        if not isinstance(value, dict):
            raise ConfigError(f"{key} must be a mapping")
        for name, setting in value.items():
            if name not in config[key]:
                raise ConfigError(f"unknown setting: {key}.{name}")
            config[key][name] = setting
    return config


def _validate(config, raw):
    def check(ok, message):
        if not ok:
            raise ConfigError(message)

    def number(value, low, high, kind=(int, float)):
        return isinstance(value, kind) and not isinstance(value, bool) and low <= value <= high

    plugin, triage = config["plugin"], config["triage"]
    check(re.fullmatch(r"[a-z0-9-]+", str(plugin["slug"] or "")), "plugin.slug is missing or invalid")
    main_file = PurePosixPath(str(plugin["main_file"] or ""))
    check(main_file.suffix == ".php" and not main_file.is_absolute() and ".." not in main_file.parts,
          "plugin.main_file must be a .php path inside the repo")
    check(config["source"] in SOURCE_NAMES, f"source must be one of: {', '.join(SOURCE_NAMES)}")
    check(re.fullmatch(r"[A-Za-z0-9-]+", str(config["notify"]["assignee"] or "")),
          "notify.assignee must be a GitHub username")

    check(triage["provider"] in PROVIDERS, f"triage.provider must be one of: {', '.join(PROVIDERS)}")
    if triage["provider"] == "anthropic":
        # The defaults point at Gemini, so they make no sense for this provider.
        check("model" in raw["triage"], "triage.model is required when provider is anthropic")
    check(isinstance(triage["model"], str) and triage["model"], "triage.model must be a model name")
    url = urlparse(str(triage["base_url"]))
    check(url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")),
          "triage.base_url must use https (http is allowed for localhost only)")
    check(number(triage["min_confidence"], 0, 1), "triage.min_confidence must be between 0 and 1")
    check(number(triage["max_topics_per_run"], 1, 30, int), "triage.max_topics_per_run must be 1 to 30")
    check(number(triage["max_topic_age_days"], 1, 365), "triage.max_topic_age_days must be 1 to 365")

    fix = config["fix"]
    check(number(fix["max_turns"], 1, 200, int), "fix.max_turns must be 1 to 200")
    check(isinstance(fix["checks"], list) and all(isinstance(c, str) and c.strip() for c in fix["checks"]),
          "fix.checks must be a list of commands")
    check(plugin["version_constant"] is None or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(plugin["version_constant"])),
          "plugin.version_constant must be a PHP constant name")

    release = config["release"]
    check(release["bump"] in ("patch", "minor", "major"), "release.bump must be patch, minor or major")
    check(isinstance(release["build"], list) and all(isinstance(c, str) and c.strip() for c in release["build"]),
          "release.build must be a list of commands")
    check(isinstance(release["wporg_deploy"], bool), "release.wporg_deploy must be true or false")


if __name__ == "__main__":
    try:
        load(sys.argv[1])
    except ConfigError as problem:
        sys.exit(f"Problem in {sys.argv[1]}: {problem}")
    print("Config OK")
