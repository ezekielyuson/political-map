"""Describe the bills that have had a roll-call vote.

For every bill or resolution in ``roll_calls`` this fetches its bill
status file from the Government Publishing Office's bulk data (no API
key) and stores the title, the sponsor, the policy area, the latest
action and the plain-language summary written by the Congressional
Research Service, a nonpartisan arm of the Library of Congress. A bill
that is only a few days old may not have a summary yet.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple, dataclass
from pathlib import Path

import httpx

from pge.graph.db import GraphDB

BASE = "https://www.govinfo.gov/bulkdata/BILLSTATUS"
_TYPES = {
    "H.R.": "hr", "S.": "s", "H.Res.": "hres", "S.Res.": "sres",
    "H.J.Res.": "hjres", "S.J.Res.": "sjres", "H.Con.Res.": "hconres", "S.Con.Res.": "sconres",
}
_MEASURE = re.compile(r"^([A-Za-z.]+)\s*(\d+)$")
_BREAK = re.compile(r"</(p|li|ul|ol|div)>|<br\s*/?>", re.I)
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Bill:
    congress: int
    measure: str
    title: str | None
    summary: str | None
    summary_stage: str | None
    summary_date: str | None
    policy_area: str | None
    sponsor_id: str | None
    sponsor_name: str | None
    sponsor_party: str | None
    sponsor_state: str | None
    cosponsors: int
    introduced: str | None
    latest_action: str | None
    latest_action_date: str | None
    url: str | None
    source_url: str


def status_url(congress: int, measure: str) -> str | None:
    """``(119, "H.R. 747")`` -> the bill status file's address; ``None`` for
    anything that is not a bill or resolution (nominations, treaties)."""
    m = _MEASURE.match(measure.strip())
    if not m or m.group(1) not in _TYPES:
        return None
    kind = _TYPES[m.group(1)]
    return f"{BASE}/{congress}/{kind}/BILLSTATUS-{congress}{kind}{m.group(2)}.xml"


def plain_text(markup: str) -> str:
    """Summary HTML -> paragraphs separated by blank lines."""
    text = _TAG.sub("", _BREAK.sub("\n\n", markup))
    paragraphs = [" ".join(html.unescape(p).split()) for p in text.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


def parse(xml: bytes, congress: int, measure: str, source_url: str) -> Bill:
    bill = ET.fromstring(xml).find("bill")
    if bill is None:
        raise ValueError("no <bill> element")

    def text(path: str) -> str | None:
        value = bill.findtext(path)
        return value.strip() if value and value.strip() else None

    # The most recent summary describes the bill as it last stood.
    summaries = sorted(
        bill.findall("summaries/summary"),
        key=lambda s: (s.findtext("actionDate") or "", s.findtext("versionCode") or ""),
    )
    latest = summaries[-1] if summaries else None
    title = text("title")
    summary = plain_text(latest.findtext("text") or "") if latest is not None else None
    if summary and title:
        # Summaries open with the bill's short title on its own line.
        first, _, rest = summary.partition("\n\n")
        if rest and len(first) < 200 and not first.endswith("."):
            summary = rest
    sponsor = bill.find("sponsors/item")

    def of(el: ET.Element | None, tag: str) -> str | None:
        return (el.findtext(tag) or "").strip() or None if el is not None else None

    name = " ".join(filter(None, [of(sponsor, "firstName"), of(sponsor, "lastName")])) or None
    bioguide = of(sponsor, "bioguideId")
    return Bill(
        congress=congress,
        measure=measure,
        title=title,
        summary=summary or None,
        summary_stage=of(latest, "actionDesc"),
        summary_date=of(latest, "actionDate"),
        policy_area=text("policyArea/name"),
        sponsor_id=f"pol:{bioguide}" if bioguide else None,
        sponsor_name=name.title() if name and name.isupper() else name,
        sponsor_party=of(sponsor, "party"),
        sponsor_state=of(sponsor, "state"),
        cosponsors=len(bill.findall("cosponsors/item")),
        introduced=text("introducedDate"),
        latest_action=text("latestAction/text"),
        latest_action_date=text("latestAction/actionDate"),
        url=text("legislationUrl"),
        source_url=source_url,
    )


def _fetch(client: httpx.Client, url: str, cache_dir: Path | None) -> bytes | None:
    cached = cache_dir / url.rsplit("/", 1)[-1] if cache_dir else None
    if cached and cached.exists():
        return cached.read_bytes()
    for _ in range(3):
        try:
            resp = client.get(url)
        except httpx.HTTPError:
            continue
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            if cached:
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(resp.content)
            return resp.content
    return None


def ingest(db: GraphDB, cache_dir: Path | None = None, workers: int = 8) -> dict[str, int]:
    """Describe every bill in ``roll_calls``; replaces what was stored."""
    wanted = [
        (congress, measure, url)
        for congress, measure in db.conn.execute(
            "SELECT DISTINCT congress, measure FROM roll_calls WHERE measure IS NOT NULL"
        ).fetchall()
        if (url := status_url(congress, measure))
    ]
    bills: list[Bill] = []
    with (
        httpx.Client(timeout=60.0, follow_redirects=True) as client,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        bodies = pool.map(lambda w: _fetch(client, w[2], cache_dir), wanted)
        for (congress, measure, url), body in zip(wanted, bodies, strict=True):
            if body is None:
                continue
            try:
                bills.append(parse(body, congress, measure, url))
            except (ET.ParseError, ValueError):
                continue
    if bills:
        db.conn.execute("DELETE FROM bills")
        db.conn.executemany(
            f"INSERT INTO bills VALUES ({', '.join('?' * 17)})", [astuple(b) for b in bills]
        )
    return {
        "wanted": len(wanted),
        "bills": len(bills),
        "with_summary": sum(1 for b in bills if b.summary),
    }
