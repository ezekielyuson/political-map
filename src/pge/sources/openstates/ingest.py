"""Load governors, statewide officers, state legislators and mayors."""

from __future__ import annotations

import io
import tarfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import yaml

from pge.graph.db import GraphDB
from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode

ARCHIVE_URL = "https://github.com/openstates/people/archive/refs/heads/main.tar.gz"
FOLDERS = ("executive", "legislature", "municipalities")
ID_PREFIX = "pol:os:"

# Open States role type -> (level, office).
_OFFICES: dict[str, tuple[str, str]] = {
    "governor": ("state", "governor"),
    "lt_governor": ("state", "lt_governor"),
    "attorney general": ("state", "attorney_general"),
    "secretary of state": ("state", "secretary_of_state"),
    "chief election officer": ("state", "chief_election_officer"),
    "treasurer": ("state", "treasurer"),
    "auditor": ("state", "auditor"),
    "upper": ("state", "state_upper"),
    "lower": ("state", "state_lower"),
    "legislature": ("state", "state_legislature"),
    "mayor": ("local", "mayor"),
}
_PARTIES = {
    "Democratic": "DEM",
    "Democratic-Farmer-Labor": "DEM",
    "Republican": "REP",
    "Independent": "IND",
}


def download(dest: Path) -> Path:
    """Fetch the dataset archive and unpack the folders we read into ``dest``."""
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        resp = client.get(ARCHIVE_URL)
        resp.raise_for_status()
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tar:
        for member in tar:
            # <repo>-main/data/<state>/<folder>/<file>.yml or .../municipalities.yml
            parts = Path(member.name).parts[1:]
            if not member.isfile() or len(parts) < 3 or parts[0] != "data":
                continue
            if not member.name.endswith(".yml"):
                continue
            if not (parts[2] in FOLDERS or parts[2] == "municipalities.yml"):
                continue
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is not None:
                target.write_bytes(extracted.read())
    return dest


def _as_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def pick_role(roles: list[dict[str, Any]], today: date) -> dict[str, Any] | None:
    """The role in force today, else the one whose listed term ended last."""
    known = [r for r in roles if r.get("type") in _OFFICES]
    if not known:
        return None

    def current(r: dict[str, Any]) -> bool:
        start, end = _as_date(r.get("start_date")), _as_date(r.get("end_date"))
        return (start is None or start <= today) and (end is None or end >= today)

    def recency(r: dict[str, Any]) -> tuple[date, date]:
        return (
            _as_date(r.get("end_date")) or date.max,
            _as_date(r.get("start_date")) or date.min,
        )

    live = [r for r in known if current(r)]
    return max(live or known, key=recency)


def _place_name(jurisdiction: str, names: dict[str, str]) -> str | None:
    if jurisdiction in names:
        return names[jurisdiction]
    for part in jurisdiction.split("/"):
        if part.startswith("place:"):
            return part.removeprefix("place:").replace("_", " ").title()
    return None


def person_to_node(
    record: dict[str, Any], state: str, place_names: dict[str, str], today: date
) -> PoliticianNode | None:
    role = pick_role(record.get("roles") or [], today)
    ocd_id = record.get("id") or ""
    if role is None or not ocd_id.startswith("ocd-person/") or not record.get("name"):
        return None
    level, office = _OFFICES[role["type"]]
    term_end = _as_date(role.get("end_date"))
    # A statewide officer or legislator whose term ended over a year ago is a
    # leftover file, not the office holder. Mayors are kept: their listed
    # end dates lag re-elections, and the API reports the term as lapsed.
    if office != "mayor" and term_end and (today - term_end).days > 365:
        return None
    parties = record.get("party") or []
    party_name = parties[0].get("name") if parties else None
    # New York fusion tickets: "Democratic/Working Families" -> Democratic.
    major = party_name.split("/")[0] if party_name else None
    sources = record.get("sources") or record.get("links") or []
    return PoliticianNode(
        id=ID_PREFIX + ocd_id.removeprefix("ocd-person/"),
        external_ids={"openstates": ocd_id},
        name=" ".join(str(record["name"]).split()),
        state=state,
        party=_PARTIES.get(major, party_name) if major else None,
        birth_date=_as_date(record.get("birth_date")),
        district=str(role["district"]) if role.get("district") is not None else None,
        level=level,  # type: ignore[arg-type]
        office=office,
        jurisdiction=(
            _place_name(role.get("jurisdiction") or "", place_names)
            if office == "mayor"
            else None
        ),
        term_start=_as_date(role.get("start_date")),
        term_end=term_end,
        source_url=sources[0].get("url") if sources else None,
    )


def _iter_state_dirs(root: Path) -> Iterator[tuple[str, Path]]:
    data = root / "data" if (root / "data").is_dir() else root
    for state_dir in sorted(p for p in data.iterdir() if p.is_dir()):
        # ``us`` is Congress, which comes from congress-legislators instead.
        if len(state_dir.name) == 2 and state_dir.name != "us":
            yield state_dir.name.upper(), state_dir


def ingest_officials(
    db: GraphDB, root: Path, *, today: date | None = None
) -> dict[str, int]:
    """Upsert every official under ``root`` and drop ones no longer listed.

    ``root`` is a checkout (or :func:`download` output) of openstates/people.
    Idempotent.
    """
    today = today or date.today()
    counts: dict[str, int] = {}
    seen: set[str] = set()
    for state, state_dir in _iter_state_dirs(root):
        place_names: dict[str, str] = {}
        index = state_dir / "municipalities.yml"
        if index.exists():
            for entry in yaml.safe_load(index.read_bytes()) or []:
                if entry.get("id") and entry.get("name"):
                    place_names[entry["id"]] = entry["name"]
        for folder in FOLDERS:
            for path in sorted((state_dir / folder).glob("*.yml")):
                record = yaml.safe_load(path.read_bytes()) or {}
                node = person_to_node(record, state, place_names, today)
                if node is None:
                    continue
                upsert_node(db, node)
                seen.add(node.id)
                counts[node.office or "other"] = counts.get(node.office or "other", 0) + 1

    # People who left office move to the dataset's ``retired`` folder, which
    # we don't read; remove their nodes so the graph matches the source.
    stale = [
        r[0]
        for r in db.conn.execute("SELECT id FROM nodes WHERE id LIKE ?", (ID_PREFIX + "%",))
        if r[0] not in seen
    ]
    for node_id in stale:
        db.conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
    counts["removed"] = len(stale)
    return counts
