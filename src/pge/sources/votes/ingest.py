"""Download roll-call XML (cached on disk) and write it to the DB.

Votes go in two dedicated tables rather than the generic ``edges`` table:
one Congress is roughly 400k member votes, and a JSON payload per row
would dominate the database. Provenance is kept per roll call
(``source_url``); every member vote in it comes from that one document.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import yaml

from pge.graph.db import GraphDB
from pge.sources.votes.parse import (
    RollCall,
    is_house_roll_call,
    parse_house,
    parse_senate,
    parse_senate_menu,
)

DEFAULT_CACHE = Path("data/votes")
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; pge-votes-ingest)"}
_BATCH = 16


def congress_session(year: int) -> tuple[int, int]:
    """Calendar year -> (congress, session). 2025 -> (119, 1)."""
    return (year - 1789) // 2 + 1, 1 if year % 2 == 1 else 2


def house_url(year: int, number: int) -> str:
    return f"https://clerk.house.gov/evs/{year}/roll{number:03d}.xml"


def senate_menu_url(congress: int, session: int) -> str:
    return (
        "https://www.senate.gov/legislative/LIS/roll_call_lists/"
        f"vote_menu_{congress}_{session}.xml"
    )


def senate_url(congress: int, session: int, number: int) -> str:
    return (
        "https://www.senate.gov/legislative/LIS/roll_call_votes/"
        f"vote{congress}{session}/vote_{congress}_{session}_{number:05d}.xml"
    )


def _get(client: httpx.Client, url: str) -> bytes | None:
    """GET with a few retries. None for a 404."""
    for attempt in range(4):
        try:
            resp = client.get(url)
        except httpx.HTTPError:
            time.sleep(1 + attempt)
            continue
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return resp.content
        time.sleep(1 + attempt)
    raise RuntimeError(f"could not fetch {url}")


def _cached(
    client: httpx.Client, url: str, path: Path, valid: Callable[[bytes], bool]
) -> bytes | None:
    if path.exists():
        return path.read_bytes()
    body = _get(client, url)
    if body is None or not valid(body):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return body


def lis_to_bioguide(legislator_files: Iterable[Path]) -> dict[str, str]:
    """Senate LIS member id -> bioguide, from congress-legislators YAML."""
    out: dict[str, str] = {}
    for p in legislator_files:
        if not p.exists():
            continue
        with p.open("rb") as f:
            for record in yaml.safe_load(f) or []:
                ids = record.get("id") or {}
                if ids.get("lis") and ids.get("bioguide"):
                    out[ids["lis"]] = ids["bioguide"]
    return out


def write_roll_call(
    db: GraphDB, rc: RollCall, source_url: str, member_key: Callable[[str], str | None]
) -> int:
    """Upsert one roll call and replace its member votes. Idempotent."""
    db.conn.execute(
        """
        INSERT INTO roll_calls(
            id, chamber, congress, session, number, voted_at, question, result,
            category, measure, title, yeas, nays, present, not_voting, source_url
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            voted_at = excluded.voted_at, question = excluded.question,
            result = excluded.result, category = excluded.category,
            measure = excluded.measure, title = excluded.title,
            yeas = excluded.yeas, nays = excluded.nays,
            present = excluded.present, not_voting = excluded.not_voting,
            source_url = excluded.source_url
        """,
        (
            rc.id, rc.chamber, rc.congress, rc.session, rc.number, rc.voted_at,
            rc.question, rc.result, rc.category, rc.measure, rc.title,
            rc.yeas, rc.nays, rc.present, rc.not_voting, source_url,
        ),
    )
    db.conn.execute("DELETE FROM member_votes WHERE roll_call_id = ?", (rc.id,))
    rows = []
    for key, position in rc.votes:
        bioguide = member_key(key)
        if bioguide:
            rows.append((rc.id, f"pol:{bioguide}", position))
    db.conn.executemany(
        "INSERT OR REPLACE INTO member_votes(roll_call_id, politician_id, position) "
        "VALUES (?, ?, ?)",
        rows,
    )
    return len(rows)


def _batches(numbers: Iterable[int]) -> Iterator[list[int]]:
    batch: list[int] = []
    for n in numbers:
        batch.append(n)
        if len(batch) == _BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _house_numbers(limit: int | None) -> Iterator[int]:
    n = 1
    while limit is None or n <= limit:
        yield n
        n += 1


def ingest_house(
    db: GraphDB, *, year: int, cache_dir: Path = DEFAULT_CACHE, limit: int | None = None
) -> dict[str, int]:
    """Roll calls 1..N for a year. The Clerk has no index, so we walk the
    numbers until one is missing."""
    counts = {"roll_calls": 0, "member_votes": 0}
    with httpx.Client(headers=_HEADERS, timeout=30, follow_redirects=True) as client:

        def fetch(n: int) -> tuple[int, bytes | None]:
            path = cache_dir / f"house-{year}" / f"roll{n:03d}.xml"
            return n, _cached(client, house_url(year, n), path, is_house_roll_call)

        with ThreadPoolExecutor(max_workers=4) as pool:
            for batch in _batches(_house_numbers(limit)):
                done = False
                for n, body in pool.map(fetch, batch):
                    if body is None:
                        done = True
                        break
                    rc = parse_house(body)
                    counts["member_votes"] += write_roll_call(
                        db, rc, house_url(year, n), lambda key: key
                    )
                    counts["roll_calls"] += 1
                db.conn.commit()
                if done:
                    break
    return counts


def ingest_senate(
    db: GraphDB,
    *,
    year: int,
    legislator_files: Iterable[Path],
    cache_dir: Path = DEFAULT_CACHE,
    limit: int | None = None,
) -> dict[str, int]:
    congress, session = congress_session(year)
    lis = lis_to_bioguide(legislator_files)
    counts = {"roll_calls": 0, "member_votes": 0}
    with httpx.Client(headers=_HEADERS, timeout=30, follow_redirects=True) as client:
        menu = _get(client, senate_menu_url(congress, session))
        if menu is None:
            return counts
        numbers = parse_senate_menu(menu)
        if limit is not None:
            numbers = numbers[:limit]

        def fetch(n: int) -> tuple[int, bytes | None]:
            path = cache_dir / f"senate-{congress}-{session}" / f"vote{n:05d}.xml"
            url = senate_url(congress, session, n)
            return n, _cached(client, url, path, lambda b: b"<roll_call_vote" in b[:500])

        with ThreadPoolExecutor(max_workers=4) as pool:
            for batch in _batches(numbers):
                for n, body in pool.map(fetch, batch):
                    if body is None:
                        continue
                    rc = parse_senate(body)
                    counts["member_votes"] += write_roll_call(
                        db, rc, senate_url(congress, session, n), lis.get
                    )
                    counts["roll_calls"] += 1
                db.conn.commit()
    return counts
