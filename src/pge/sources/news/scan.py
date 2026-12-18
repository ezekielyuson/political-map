"""Count how often national politicians are named by major news outlets.

Every few hours a scheduled job (``.github/workflows/news.yml``) reads the
politics feeds of the outlets below and records which current members of
Congress, governors, and the President and Vice President each new article
names (the last three come from ``seeds/news/executives.csv``). The record is a small file committed to
the repository, ``seeds/news/mentions.csv``: date, outlet, member, the
headline and a link to the article. No article text is kept.

How a member is matched:

* by full name, as first name or nickname plus last name ("Chuck Schumer",
  "Charles Schumer");
* by title and last name ("Sen. Schumer", "Speaker Johnson") when that
  last name belongs to only one member the title could describe.

A last name alone is never enough, so a member mentioned only as "Johnson"
further down an article is missed when the feed carries just the headline
and summary. The one exception is the sitting President, whom headlines
call by surname alone ("Trump signs ..."); "Trump Jr." and the like are
not counted. Feeds differ in how much text they include, so counts are a
measure of attention, not an exact tally. An article counts once per
member however many times it names them.

Feeds only list an outlet's latest stories, so history starts on the day
scanning began and builds from there.
"""

from __future__ import annotations

import csv
import html
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import yaml

from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode
from pge.sources.news.executives import EXECUTIVES
from pge.sources.news.executives import read as read_executives

FEEDS: dict[str, list[str]] = {
    "New York Times": ["https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml"],
    "Fox News": ["https://moxie.foxnews.com/google-publisher/politics.xml"],
    "Washington Post": ["https://feeds.washingtonpost.com/rss/politics"],
    "NPR": ["https://feeds.npr.org/1014/rss.xml"],
    "Politico": [
        "https://rss.politico.com/politics-news.xml",
        "https://rss.politico.com/congress.xml",
    ],
    "NBC News": ["https://feeds.nbcnews.com/nbcnews/public/politics"],
    "CBS News": ["https://www.cbsnews.com/latest/rss/politics"],
    "The Hill": [
        "https://thehill.com/homenews/feed/",
        "https://thehill.com/homenews/senate/feed/",
        "https://thehill.com/homenews/house/feed/",
    ],
}
MENTIONS = Path("seeds/news/mentions.csv")
FIELDS = ["published", "outlet", "politician_id", "title", "link"]
KEEP_DAYS = 400
_TAG = re.compile(r"<[^>]+>")
_SENATE_TITLES = r"Sen\.|Sens\.|Senator|Senators"
_HOUSE_TITLES = r"Rep\.|Reps\.|Representative|Congressman|Congresswoman"
_ANY_TITLES = r"Speaker|Leader|Whip|Chairman|Chairwoman|Chair"
_EXEC_TITLES = {
    "governor": r"Gov\.|Govs\.|Governor|Governors",
    "president": r"President",
    "vice_president": r"Vice President|VP",
}
# After the President's surname these mean someone or something else.
_NOT_PRESIDENT = r"Jr|Organization|Org|Media|Tower|Hotel|family|administration official"


@dataclass(frozen=True)
class Article:
    outlet: str
    link: str
    title: str
    text: str  # headline plus whatever summary or body the feed carries
    published: date


class NameIndex:
    """Finds tracked politicians named in a piece of text."""

    def __init__(self, legislators: list[dict], executives: list[dict] | None = None) -> None:
        full: dict[str, set[str]] = defaultdict(set)
        by_last: dict[str, dict[str, set[str]]] = {
            key: defaultdict(set) for key in ("sen", "rep", "any", *_EXEC_TITLES)
        }
        president = None
        for person in executives or []:
            pid, last = person["id"], person["last"]
            for first in {person["first"], person.get("nickname")} - {None, ""}:
                # "J.D. Vance" is as often written "JD Vance".
                for variant in {first, first.replace(".", ""), first.replace(".", "").replace(" ", "")}:
                    full[f"{variant} {last}"].add(pid)
            full[person["name"]].add(pid)
            by_last[person["office"]][last].add(pid)
            if person["office"] == "president":
                president = (pid, last)
        for person in legislators:
            pid = f"pol:{person['id']['bioguide']}"
            name = person["name"]
            last = name["last"]
            for first in {name.get("first"), name.get("nickname")} - {None}:
                full[f"{first} {last}"].add(pid)
            if name.get("official_full"):
                full[name["official_full"]].add(pid)
            chamber = "sen" if person["terms"][-1]["type"] == "sen" else "rep"
            by_last[chamber][last].add(pid)
            by_last["any"][last].add(pid)
        # A name shared by two members identifies neither.
        self._full = {n: next(iter(ids)) for n, ids in full.items() if len(ids) == 1}
        self._titled = {
            key: {last: next(iter(ids)) for last, ids in names.items() if len(ids) == 1}
            for key, names in by_last.items()
        }
        self._full_re = self._alternation(self._full)
        titles = {"sen": _SENATE_TITLES, "rep": _HOUSE_TITLES, "any": _ANY_TITLES, **_EXEC_TITLES}
        self._titled_re = {
            key: self._titled_pattern(titles[key], names)
            for key, names in self._titled.items()
            if names
        }
        self._president = president[0] if president else None
        # "Donald Trump Jr." and "the Trump Organization" are removed before
        # matching, then the surname alone counts.
        self._not_president_re = self._president_re = None
        if president:
            last = re.escape(president[1])
            self._not_president_re = re.compile(
                rf"(?:[A-Z][\w.]*\s+)?{last}\s+(?:{_NOT_PRESIDENT})\b"
            )
            self._president_re = re.compile(rf"(?<![\w-]){last}(?![\w-])")

    @staticmethod
    def _alternation(names: dict[str, str]) -> re.Pattern[str]:
        longest_first = sorted(names, key=len, reverse=True)
        if not names:
            return re.compile(r"(?!)")
        return re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, longest_first)) + r")(?![\w-])")

    @staticmethod
    def _titled_pattern(titles: str, names: dict[str, str]) -> re.Pattern[str]:
        longest_first = sorted(names, key=len, reverse=True)
        # "Sen. Schumer" and "Sen. Chuck Schumer (D-N.Y.)" alike.
        return re.compile(
            rf"(?:{titles})\s+(?:[A-Z][\w.'-]*\s+){{0,2}}("
            + "|".join(map(re.escape, longest_first))
            + r")(?![\w-])"
        )

    def find(self, text: str) -> set[str]:
        if self._not_president_re:
            text = self._not_president_re.sub(" ", text)
        found = {self._full[m] for m in self._full_re.findall(text)}
        for key, pattern in self._titled_re.items():
            found.update(self._titled[key][m] for m in pattern.findall(text))
        if self._president_re and self._president_re.search(text):
            found.add(self._president)
        return found


def load_legislators(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _clean(markup: str | None) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", html.unescape(markup or ""))).split())


def parse_feed(xml: bytes, outlet: str, today: date) -> list[Article]:
    """Articles in one RSS feed. Items without a link are skipped."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip().split("?")[0]
        title = _clean(item.findtext("title"))
        if not link or not title:
            continue
        body = " ".join(
            _clean(el.text)
            for el in item
            if el.tag == "description" or el.tag.endswith("}encoded")
        )
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").date()
        except (TypeError, ValueError):
            published = today
        out.append(Article(outlet, link, title, f"{title}. {body}", min(published, today)))
    return out


def fetch_articles(today: date, feeds: dict[str, list[str]] = FEEDS) -> tuple[list[Article], list[str]]:
    """Everything currently in the feeds, plus the feeds that failed."""
    articles: dict[str, Article] = {}
    failed = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; feed-reader)"}
    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        for outlet, urls in feeds.items():
            for url in urls:
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except httpx.HTTPError:
                    failed.append(url)
                    continue
                for article in parse_feed(resp.content, outlet, today):
                    articles.setdefault(article.link, article)
    return list(articles.values()), failed


def read_mentions(path: Path = MENTIONS) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def merge(existing: list[dict], articles: list[Article], index: NameIndex, today: date) -> list[dict]:
    """Add mentions from ``articles`` that are not recorded yet; drop old rows."""
    seen = {(r["link"], r["politician_id"]) for r in existing}
    rows = list(existing)
    for article in articles:
        for pid in sorted(index.find(article.text)):
            if (article.link, pid) not in seen:
                seen.add((article.link, pid))
                rows.append(
                    {
                        "published": article.published.isoformat(), "outlet": article.outlet,
                        "politician_id": pid, "title": article.title, "link": article.link,
                    }
                )
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    rows = [r for r in rows if r["published"] >= cutoff]
    rows.sort(key=lambda r: (r["published"], r["outlet"], r["link"], r["politician_id"]))
    return rows


def write_mentions(rows: list[dict], path: Path = MENTIONS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def scan(
    legislators_yaml: Path, path: Path = MENTIONS, executives_path: Path = EXECUTIVES
) -> dict[str, int]:
    """Read the feeds and add what is new to the mentions file."""
    today = datetime.now(UTC).date()
    index = NameIndex(load_legislators(legislators_yaml), read_executives(executives_path))
    articles, failed = fetch_articles(today)
    before = read_mentions(path)
    after = merge(before, articles, index, today)
    write_mentions(after, path)
    return {
        "articles": len(articles),
        "new_mentions": len(after) - len(before),
        "mentions": len(after),
        "feeds_failed": len(failed),
    }


def ingest(db, path: Path = MENTIONS, executives_path: Path = EXECUTIVES) -> dict[str, int]:
    """Load the mentions file into the database, replacing what was there."""
    rows = read_mentions(path)
    tracked = read_executives(executives_path)
    db.conn.execute("DELETE FROM news_executives")
    db.conn.executemany(
        "INSERT OR REPLACE INTO news_executives VALUES (?, ?, ?, ?, ?)",
        [(e["id"], e["name"], e["office"], e["state"] or None, e["party"] or None) for e in tracked],
    )
    for e in tracked:
        # So each has a profile page even where the officials step has not run.
        if db.conn.execute("SELECT 1 FROM nodes WHERE id = ?", (e["id"],)).fetchone() is None:
            federal = e["office"] != "governor"
            upsert_node(
                db,
                PoliticianNode(
                    id=e["id"], name=e["name"], state=e["state"] or None, party=e["party"] or None,
                    chamber="executive" if federal else None,
                    level="federal" if federal else "state", office=e["office"],
                ),
            )
    db.conn.execute("DELETE FROM news_mentions")
    db.conn.executemany(
        "INSERT OR IGNORE INTO news_mentions VALUES (?, ?, ?, ?, ?)",
        [(r["link"], r["politician_id"], r["outlet"], r["published"], r["title"]) for r in rows],
    )
    return {"mentions": len(rows), "executives": len(tracked)}
