"""Load the committed company-giving extract (see ``extract``)."""

from __future__ import annotations

import csv
from pathlib import Path

from pge.graph.db import GraphDB
from pge.sources.companies.registry import REGISTRY, Matcher

SEED_DIR = Path("seeds/companies")


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def ingest_cycle(
    db: GraphDB, cycle: int, seed_dir: Path = SEED_DIR, registry: Path = REGISTRY
) -> dict[str, int]:
    """Replace everything stored for ``cycle``; refresh the company list."""
    matcher = Matcher(registry)
    totals = _rows(seed_dir / f"company_totals_{cycle}.csv")
    recipients = _rows(seed_dir / f"company_recipients_{cycle}.csv")
    conn = db.conn
    conn.execute("DELETE FROM companies")
    conn.executemany(
        "INSERT INTO companies VALUES (?, ?, ?)",
        [(c.slug, c.name, c.sector) for c in matcher.companies],
    )
    for table in ("company_giving", "company_recipients", "company_donors"):
        conn.execute(f"DELETE FROM {table} WHERE cycle = ?", (cycle,))
    conn.executemany(
        "INSERT INTO company_giving VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                r["slug"], cycle, r["grp"], int(r["donors"]), int(r["donors_dem"]),
                int(r["donors_rep"]), int(r["gifts"]),
                int(r["to_dem"]) * 100, int(r["to_rep"]) * 100, int(r["to_unknown"]) * 100,
            )
            for r in totals
        ],
    )
    conn.executemany(
        "INSERT INTO company_recipients VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                r["slug"], cycle, r["grp"], r["recipient_id"], r["name"], r["kind"],
                r["lean"] or None, int(r["amount"]) * 100, int(r["gifts"]),
            )
            for r in recipients
        ],
    )
    by_state = {"candidates": 0}
    cand_file = seed_dir / f"company_candidates_{cycle}.csv"
    for table in ("company_candidates", "company_home"):
        conn.execute(f"DELETE FROM {table} WHERE cycle = ?", (cycle,))
    if cand_file.exists():
        rows = _rows(cand_file)
        conn.executemany(
            "INSERT INTO company_candidates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (r["slug"], cycle, r["cand_id"], r["name"], r["party"] or None, r["office"],
                 r["state"] or "US", r["district"] or None,
                 int(r["people"]) * 100, int(r["pac"]) * 100)
                for r in rows
            ],
        )
        conn.executemany(
            "INSERT INTO company_home VALUES (?, ?, ?, ?, ?)",
            [
                (r["slug"], cycle, r["state"], int(r["amount"]) * 100, int(r["donors"]))
                for r in _rows(seed_dir / f"company_home_{cycle}.csv")
            ],
        )
        by_state["candidates"] = len(rows)
    # Link big donors by the employer they reported.
    linked = 0
    for donor_id, employer in conn.execute(
        "SELECT donor_id, employer FROM donors WHERE cycle = ? AND employer IS NOT NULL", (cycle,)
    ).fetchall():
        slug = matcher.match(employer)
        if slug:
            conn.execute("INSERT INTO company_donors VALUES (?, ?, ?)", (slug, cycle, donor_id))
            linked += 1
    return {"companies": len({r["slug"] for r in totals}), "recipients": len(recipients),
            "big_donors": linked, **by_state}
