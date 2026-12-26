"""Report sources.

To add one, create sources/<name>.py (dashes become underscores) with

    fetch(config, local_file=None) -> list[Topic]

and add its name to SOURCE_NAMES. Nothing else needs to change.
"""
import importlib
from dataclasses import dataclass


@dataclass
class Topic:
    url: str        # unique and permanent: it is the dedup key
    title: str
    body: str       # plain text, UNTRUSTED
    published: str  # ISO 8601 with timezone


SOURCE_NAMES = ("wporg",)


def fetch(config, local_file=None):
    module = importlib.import_module("sources." + config["source"].replace("-", "_"))
    return module.fetch(config, local_file)
