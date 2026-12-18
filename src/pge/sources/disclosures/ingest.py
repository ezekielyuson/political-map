"""Load the disclosure seed files into the database."""

from __future__ import annotations

import csv
from pathlib import Path

from pge.graph.db import GraphDB
from pge.sources.disclosures.extract import FILING_FIELDS, HOLDING_FIELDS, SEEDS, TRADE_FIELDS

_TABLES = {
    "disclosure_filings": ("filings.csv", FILING_FIELDS),
    "disclosure_trades": ("trades.csv", TRADE_FIELDS),
    "disclosure_holdings": ("holdings.csv", HOLDING_FIELDS),
}


def ingest(db: GraphDB, seeds: Path = SEEDS) -> dict[str, int]:
    """Replace the disclosure tables with what the seed files hold."""
    counts = {}
    for table, (name, fields) in _TABLES.items():
        path = seeds / name
        rows = []
        if path.exists():
            with path.open(encoding="utf-8", newline="") as f:
                rows = [tuple(r[c] if r[c] != "" else None for c in fields) for r in csv.DictReader(f)]
        db.conn.execute(f"DELETE FROM {table}")
        db.conn.executemany(
            f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})", rows
        )
        counts[name.removesuffix(".csv")] = len(rows)
    return counts
