"""Load presidential results by state into ``state_results``."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

import httpx

from pge.graph.db import GraphDB

DATASET_DOI = "doi:10.7910/DVN/42MVDX"
_API = "https://dataverse.harvard.edu/api"
SOURCE_URL = "https://doi.org/10.7910/DVN/42MVDX"


@dataclass
class StateResult:
    office: str
    year: int
    state: str
    dem_votes: int
    rep_votes: int
    total_votes: int
    dem_candidate: str | None
    rep_candidate: str | None


def download(dest: Path) -> Path:
    """Find the results CSV in the dataset and save it to ``dest``."""
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        meta = client.get(
            f"{_API}/datasets/:persistentId/", params={"persistentId": DATASET_DOI}
        )
        meta.raise_for_status()
        files = meta.json()["data"]["latestVersion"]["files"]
        file_id = next(
            f["dataFile"]["id"]
            for f in files
            if f["dataFile"]["filename"].endswith("president.csv")
        )
        body = client.get(f"{_API}/access/datafile/{file_id}", params={"format": "original"})
        body.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body.content)
    return dest


def _display_name(raw: str) -> str:
    """``"HARRIS, KAMALA D."`` -> ``"Kamala D. Harris"``."""
    last, _, first = raw.partition(",")
    name = f"{first.strip()} {last.strip()}".strip() if first else raw.strip()
    return name.title()


def parse_president(text: str) -> list[StateResult]:
    """One row per (year, state).

    A candidate can appear on several party lines in one state (fusion
    tickets), so votes are summed per candidate; the candidate with a
    Democratic line is the Democrat, likewise the Republican.
    """
    by_contest: dict[tuple[int, str], dict[str, dict]] = {}
    totals: dict[tuple[int, str], int] = {}
    for row in csv.DictReader(io.StringIO(text)):
        key = (int(row["year"]), row["state_po"])
        try:
            votes = int(float(row["candidatevotes"] or 0))
            totals[key] = int(float(row["totalvotes"] or 0))
        except ValueError:
            continue
        candidate = row["candidate"].strip()
        if not candidate:
            continue
        slot = by_contest.setdefault(key, {}).setdefault(
            candidate, {"votes": 0, "parties": set()}
        )
        slot["votes"] += votes
        slot["parties"].add(row["party_simplified"])

    results = []
    for (year, state), candidates in sorted(by_contest.items()):
        def best(party: str, candidates: dict[str, dict] = candidates) -> tuple[str | None, int]:
            running = [(c["votes"], name) for name, c in candidates.items() if party in c["parties"]]
            if not running:
                return None, 0
            votes, name = max(running)
            return _display_name(name), votes

        dem_name, dem_votes = best("DEMOCRAT")
        rep_name, rep_votes = best("REPUBLICAN")
        results.append(
            StateResult(
                office="president",
                year=year,
                state=state,
                dem_votes=dem_votes,
                rep_votes=rep_votes,
                total_votes=totals[(year, state)],
                dem_candidate=dem_name,
                rep_candidate=rep_name,
            )
        )
    return results


def write_results(db: GraphDB, results: list[StateResult]) -> int:
    db.conn.executemany(
        """
        INSERT INTO state_results(
            office, year, state, dem_votes, rep_votes, total_votes,
            dem_candidate, rep_candidate, source_url
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(office, year, state) DO UPDATE SET
            dem_votes = excluded.dem_votes, rep_votes = excluded.rep_votes,
            total_votes = excluded.total_votes,
            dem_candidate = excluded.dem_candidate,
            rep_candidate = excluded.rep_candidate,
            source_url = excluded.source_url
        """,
        [
            (
                r.office, r.year, r.state, r.dem_votes, r.rep_votes, r.total_votes,
                r.dem_candidate, r.rep_candidate, SOURCE_URL,
            )
            for r in results
        ],
    )
    return len(results)


def ingest_president(db: GraphDB, csv_path: Path) -> dict[str, int]:
    results = parse_president(csv_path.read_text(encoding="utf-8"))
    return {
        "state_results": write_results(db, results),
        "elections": len({r.year for r in results}),
    }
