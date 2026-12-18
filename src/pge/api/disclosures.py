"""What members of Congress report owning and trading, from their own
financial disclosure filings (House Clerk). Amounts are the ranges the
law requires, not exact figures."""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, Query

from pge.graph.db import GraphDB


def _ready(db: GraphDB) -> bool:
    return (
        db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'disclosure_filings'"
        ).fetchone()
        is not None
    )


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/politicians/{node_id}/disclosures")
    def politician_disclosures(
        node_id: str,
        db: db_dep,
        trades: int = Query(25, ge=1, le=500),
        holdings: int = Query(500, ge=1, le=2000),
    ) -> dict:
        """One member's reported holdings (latest annual report) and trades,
        newest first. ``coverage`` says whether the member's chamber is
        loaded at all; ``unreadable`` lists reports filed on paper, which
        can only be opened as scanned PDFs."""
        empty = {"coverage": False, "annual": None, "holdings": [], "holdings_total": 0,
                 "holdings_range": None, "trades": [], "trades_total": 0, "trade_filings": 0,
                 "unreadable": []}
        if not _ready(db):
            return empty
        node = db.conn.execute(
            "SELECT json_extract(payload, '$.chamber') FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        filings = [
            dict(r)
            for r in db.conn.execute(
                "SELECT doc_id, kind, year, filed, url, readable, items FROM disclosure_filings "
                "WHERE politician_id = ? ORDER BY filed DESC",
                (node_id,),
            )
        ]
        # Only House reports are loaded so far (a senator who came from the
        # House still has those).
        coverage = bool(filings) or (node is not None and node[0] == "house")
        if not filings:
            return {**empty, "coverage": coverage}
        annual = next((f for f in filings if f["kind"] == "annual"), None)
        held = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT asset, held_in, ticker, asset_type, owner, value_min, value_max, value_note
                FROM disclosure_holdings WHERE politician_id = ?
                ORDER BY COALESCE(value_min, 0) DESC, asset LIMIT ?
                """,
                (node_id, holdings),
            )
        ]
        totals = db.conn.execute(
            "SELECT COUNT(*), SUM(COALESCE(value_min, 0)), SUM(COALESCE(value_max, value_min, 0)), "
            "SUM(value_min IS NOT NULL AND value_max IS NULL) "
            "FROM disclosure_holdings WHERE politician_id = ?",
            (node_id,),
        ).fetchone()
        rows = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT t.asset, t.ticker, t.asset_type, t.owner, t.tx_type, t.tx_date, t.notified,
                       t.amount_min, t.amount_max, t.account, t.note, f.filed, f.url
                FROM disclosure_trades t JOIN disclosure_filings f USING (doc_id)
                WHERE t.politician_id = ?
                -- A date typed later than the filing itself is a filer's slip.
                ORDER BY MIN(t.tx_date, f.filed) DESC, t.asset LIMIT ?
                """,
                (node_id, trades),
            )
        ]
        trades_total = db.conn.execute(
            "SELECT COUNT(*) FROM disclosure_trades WHERE politician_id = ?", (node_id,)
        ).fetchone()[0]
        return {
            "coverage": True,
            "annual": annual,
            "holdings": held,
            "holdings_total": totals[0],
            "holdings_range": (
                {"min": totals[1], "max": totals[2], "open_ended": bool(totals[3])}
                if totals[0]
                else None
            ),
            "trades": rows,
            "trades_total": trades_total,
            "trade_filings": sum(f["kind"] == "trades" for f in filings),
            "unreadable": [f for f in filings if not f["readable"]],
        }
