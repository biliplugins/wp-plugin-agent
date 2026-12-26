"""Topics from a plugin's wordpress.org support forum feed."""
import re
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from sources import Topic

FEED = "https://wordpress.org/support/plugin/{slug}/feed/"
TOPIC_URL = re.compile(r"https://wordpress\.org/support/topic/[A-Za-z0-9%_-]+/")
MAX_BODY = 8000


def fetch(config, local_file=None):
    if local_file:
        return parse(Path(local_file).read_bytes())
    request = urllib.request.Request(
        FEED.format(slug=config["plugin"]["slug"]), headers={"User-Agent": "wp-plugin-agent"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return parse(response.read())


def parse(xml):
    topics = []
    for item in ET.fromstring(xml).iter("item"):
        url = (item.findtext("link") or "").strip()
        if not TOPIC_URL.fullmatch(url):
            continue
        # Titles look like "[Plugin Name] Actual title".
        title = re.sub(r"^\[[^\]]*\]\s*", "", (item.findtext("title") or "").strip())
        # Bodies start with a "Replies: 3" paragraph that bbPress adds.
        body = re.sub(r"^Replies:\s*\d+\s*", "", html_to_text(item.findtext("description") or ""))
        published = parsedate_to_datetime(item.findtext("pubDate")).isoformat()
        topics.append(Topic(url, title or "(no title)", body[:MAX_BODY], published))
    return topics


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "br", "li", "pre", "div"):
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html):
    parser = _Text()
    parser.feed(html)
    parser.close()
    text = "\n".join(line.strip() for line in "".join(parser.parts).splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()
