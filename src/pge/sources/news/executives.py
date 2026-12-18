"""The President, Vice President and sitting governors, for the news scan.

``pge scan executives`` writes ``seeds/news/executives.csv`` from two
public datasets: the congress-legislators list of presidents and vice
presidents, and the Open States people data for governors. The scan reads
that file, so office holders change only when it is refreshed.
"""

from __future__ import annotations

import csv
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import httpx
import yaml

from pge.sources.openstates.ingest import _PARTIES, ID_PREFIX, pick_role

EXECUTIVES = Path("seeds/news/executives.csv")
FIELDS = ["id", "name", "first", "nickname", "last", "office", "state", "party"]
PRESIDENTS_URL = (
    "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/executive.yaml"
)
STATES_REPO = "https://github.com/openstates/people"
_OFFICE = {"prez": "president", "viceprez": "vice_president"}
_PARTY = {"Republican": "REP", "Democrat": "DEM", "Democratic": "DEM"}


def federal(records: list[dict], today: date) -> list[dict]:
    """Whoever holds the presidency and vice presidency on ``today``."""
    out = []
    for person in records:
        term = person["terms"][-1]
        if term["type"] not in _OFFICE or not term["start"] <= today.isoformat() <= term["end"]:
            continue
        name = person["name"]
        first = name["first"]
        full = name.get("official_full") or f"{first} {name['last']}"
        bioguide = person["id"].get("bioguide")
        slug = re.sub(r"[^a-z]+", "-", full.lower()).strip("-")
        out.append(
            {
                "id": f"pol:{bioguide}" if bioguide else f"pol:exec:{slug}",
                "name": full, "first": first, "nickname": name.get("nickname") or "",
                "last": name["last"], "office": _OFFICE[term["type"]], "state": "",
                "party": _PARTY.get(term.get("party"), term.get("party") or ""),
            }
        )
    return out


def governors(data_dir: Path, today: date) -> list[dict]:
    """One governor per state: the one in office, else the latest listed."""
    out = []
    for state_dir in sorted(p for p in data_dir.iterdir() if (p / "executive").is_dir()):
        best: tuple[tuple, dict] | None = None
        for path in sorted((state_dir / "executive").glob("*.yml")):
            record = yaml.safe_load(path.read_text(encoding="utf-8"))
            terms = [r for r in record.get("roles") or [] if r.get("type") == "governor"]
            role = pick_role(terms, today)
            if role is None or not str(record.get("id", "")).startswith("ocd-person/"):
                continue
            start, end = str(role.get("start_date") or ""), str(role.get("end_date") or "9999")
            rank = (start <= today.isoformat() <= end, end, start)
            if best is None or rank > best[0]:
                parties = record.get("party") or []
                party = (parties[0].get("name") or "").split("/")[0] if parties else ""
                name = " ".join(str(record["name"]).split())
                best = (
                    rank,
                    {
                        "id": ID_PREFIX + record["id"].removeprefix("ocd-person/"),
                        "name": name,
                        "first": record.get("given_name") or name.split()[0],
                        "nickname": "",
                        "last": record.get("family_name") or name.split()[-1],
                        "office": "governor", "state": state_dir.name.upper(),
                        "party": _PARTIES.get(party, party),
                    },
                )
        if best:
            out.append(best[1])
    return out


def fetch_state_files(work_dir: Path) -> Path:
    """Download only the state executive files; returns the ``data`` folder."""
    repo = work_dir / "openstates-people"
    shutil.rmtree(repo, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    clone = ["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout"]
    subprocess.run([*clone, STATES_REPO, str(repo)], check=True, timeout=300)
    subprocess.run(
        ["git", "sparse-checkout", "set", "--no-cone", "/data/*/executive/"],
        cwd=repo, check=True, timeout=60,
    )
    # A plain checkout honours the sparse pattern, so only ~200 files download.
    subprocess.run(["git", "checkout", "-q"], cwd=repo, check=True, timeout=300)
    return repo / "data"


def read(path: Path = EXECUTIVES) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def refresh(work_dir: Path, path: Path = EXECUTIVES) -> dict[str, int]:
    """Rebuild the executives file from the two sources."""
    today = date.today()
    resp = httpx.get(PRESIDENTS_URL, timeout=60, follow_redirects=True)
    resp.raise_for_status()
    rows = federal(yaml.safe_load(resp.text), today) + governors(fetch_state_files(work_dir), today)
    if sum(r["office"] == "governor" for r in rows) < 45 or len(rows) < 47:
        raise RuntimeError("Too few office holders found; keeping the existing file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return {"executives": len(rows), "governors": sum(r["office"] == "governor" for r in rows)}
