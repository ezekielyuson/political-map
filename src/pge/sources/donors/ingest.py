"""Load the committed big-donor extract (see ``extract``) into the database."""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

from pge.graph.db import GraphDB

SEED_DIR = Path("seeds/donors")
SOURCE_URL = "https://www.fec.gov/data/browse-data/?tab=bulk-data"


def seed_path(cycle: int, seed_dir: Path = SEED_DIR) -> Path:
    return seed_dir / f"top_donors_{cycle}.csv"


def donor_id(key: str) -> str:
    """``"MUSK|ELON"`` -> ``"musk-elon"``."""
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")


def ingest_cycle(db: GraphDB, cycle: int, path: Path) -> dict[str, int]:
    """Replace everything stored for ``cycle`` with the extract at ``path``."""
    donors: dict[str, dict] = {}
    sums: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    gifts = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            did = donor_id(row["donor_key"])
            cents = int(row["amount"]) * 100
            donors.setdefault(did, row)
            sums[did]["total"] += cents
            sums[did][row["lean"] or "unknown"] += cents
            sums[did]["committees"] += 1
            gifts.append(
                (
                    did, cycle, row["cmte_id"], row["cmte_name"], row["cmte_kind"],
                    row["lean"] or None, row["lean_basis"] or None, cents, int(row["gifts"]),
                )
            )
    db.conn.execute("DELETE FROM donors WHERE cycle = ?", (cycle,))
    db.conn.execute("DELETE FROM donor_gifts WHERE cycle = ?", (cycle,))
    db.conn.executemany(
        "INSERT INTO donors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                did, cycle, row["name"], row["city"] or None, row["state"] or None,
                row["employer"] or None, row["occupation"] or None,
                sums[did]["total"], sums[did]["DEM"], sums[did]["REP"], sums[did]["unknown"],
                sums[did]["committees"], SOURCE_URL,
            )
            for did, row in donors.items()
        ],
    )
    db.conn.executemany("INSERT INTO donor_gifts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", gifts)
    return {"donors": len(donors), "gifts": len(gifts)}
