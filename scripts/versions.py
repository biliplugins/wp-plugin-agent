"""Where a plugin states its version. Used to block edits (patch.py) and to make them (release.py)."""
import re


def patterns(path, config):
    """Regexes for the version statements in this file. Group 1 is the text before the value, group 2 the value."""
    plugin, found = config["plugin"], []
    if path == plugin["main_file"]:
        found.append(r"^([ \t/*#@]*Version:[ \t]*)(.*?)(?=[ \t\r]*$)")
    if path.lower() == "readme.txt":
        found.append(r"^([ \t/*#@]*Stable tag:[ \t]*)(.*?)(?=[ \t\r]*$)")
    if plugin["version_constant"] and path.endswith(".php"):
        name = re.escape(plugin["version_constant"])
        found.append(rf"(define\(\s*['\"]{name}['\"]\s*,\s*)([^)]*?)(?=\s*\))")
        found.append(rf"(const\s+{name}\s*=\s*)([^;]*?)(?=\s*;)")
    return [re.compile(pattern, re.M | re.I) for pattern in found]


def stated(text, path, config):
    """Every version this file states."""
    return [match[2] for pattern in patterns(path, config) for match in pattern.finditer(text)]
