"""What members of Congress report owning and trading, from their own
financial disclosure filings (House Clerk and Senate eFD). Amounts are the ranges the
law requires, not exact figures."""

from collections.abc import Callable, Iterator
from datetime import date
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


_TRADE_COLS = """t.asset, t.ticker, t.asset_type, t.owner, t.tx_type, t.tx_date,
       t.amount_min, t.amount_max, f.filed, f.url"""


def near_votes(db: GraphDB, politician_id: str, votes: list[dict], days: int = 14) -> list[dict]:
    """Add ``nearby_trades`` to each vote: what this member reported trading
    within ``days`` days either side of it (closest first, three listed).
    Closeness in time is all this shows; it does not link a trade to a vote."""
    dated = [v for v in votes if v.get("voted_at")]
    if not dated or not _ready(db):
        return votes
    trades = [
        dict(r)
        for r in db.conn.execute(
            f"""
            SELECT {_TRADE_COLS} FROM disclosure_trades t JOIN disclosure_filings f USING (doc_id)
            WHERE t.politician_id = ? AND t.tx_date BETWEEN date(?, ?) AND date(?, ?)
            """,
            (politician_id, min(v["voted_at"] for v in dated)[:10], f"-{days} days",
             max(v["voted_at"] for v in dated)[:10], f"+{days} days"),
        )
    ]
    for vote in dated:
        day = date.fromisoformat(vote["voted_at"][:10])
        near = []
        for t in trades:
            gap = (date.fromisoformat(t["tx_date"]) - day).days
            if abs(gap) <= days:
                near.append({**t, "days_from_vote": gap})
        near.sort(key=lambda t: (abs(t["days_from_vote"]), -t["amount_min"], t["asset"]))
        vote["nearby_trades"] = {"total": len(near), "days": days, "trades": near[:3]}
    return votes


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/trades")
    def trades_overview(db: db_dep, limit: int = Query(60, ge=1, le=300)) -> dict:
        """Congress-wide view: the latest reported trades, who trades most,
        and the largest reported portfolios."""
        if not _ready(db):
            return {"recent": [], "most_active": [], "largest": [], "totals": None}
        person = """n.name AS name, json_extract(n.payload, '$.party') AS party,
                    json_extract(n.payload, '$.state') AS state,
                    json_extract(n.payload, '$.chamber') AS chamber"""
        recent = db.conn.execute(
            f"""
            SELECT t.politician_id AS id, {person}, {_TRADE_COLS}
            FROM disclosure_trades t JOIN disclosure_filings f USING (doc_id)
            JOIN nodes n ON n.id = t.politician_id
            WHERE t.tx_date <= f.filed
            ORDER BY t.tx_date DESC, f.filed DESC, t.amount_min DESC LIMIT ?
            """,
            (limit,),
        )
        active = db.conn.execute(
            f"""
            SELECT t.politician_id AS id, {person}, COUNT(*) AS trades,
                   SUM(t.tx_type = 'purchase') AS bought,
                   SUM(t.tx_type IN ('sale', 'partial_sale')) AS sold,
                   SUM(t.amount_min) AS volume_min,
                   SUM(COALESCE(t.amount_max, t.amount_min)) AS volume_max,
                   MAX(t.tx_date) AS latest
            FROM disclosure_trades t JOIN nodes n ON n.id = t.politician_id
            GROUP BY t.politician_id ORDER BY trades DESC LIMIT 25
            """
        )
        largest = db.conn.execute(
            f"""
            SELECT h.politician_id AS id, {person}, COUNT(*) AS holdings, MAX(h.year) AS year,
                   SUM(COALESCE(h.value_min, 0)) AS value_min,
                   SUM(COALESCE(h.value_max, h.value_min, 0)) AS value_max,
                   SUM(h.value_min IS NOT NULL AND h.value_max IS NULL) > 0 AS open_ended
            FROM disclosure_holdings h JOIN nodes n ON n.id = h.politician_id
            GROUP BY h.politician_id ORDER BY value_min DESC LIMIT 25
            """
        )
        totals = db.conn.execute(
            """
            SELECT (SELECT COUNT(*) FROM disclosure_trades) AS trades,
                   (SELECT COUNT(DISTINCT politician_id) FROM disclosure_trades) AS traders,
                   (SELECT COUNT(DISTINCT politician_id) FROM disclosure_filings) AS members,
                   (SELECT MIN(tx_date) FROM disclosure_trades t JOIN disclosure_filings f
                      USING (doc_id) WHERE f.filed >= '2025-01-01' AND t.tx_date >= '2024-01-01')
                     AS first_date,
                   (SELECT MAX(filed) FROM disclosure_filings) AS last_filed
            """
        ).fetchone()
        return {
            "recent": [dict(r) for r in recent],
            "most_active": [dict(r) for r in active],
            "largest": [dict(r) for r in largest],
            "totals": dict(totals),
        }

    @application.get("/votes/{roll_call_id}/trades")
    def vote_trades(roll_call_id: str, db: db_dep, days: int = Query(14, ge=1, le=60)) -> dict:
        """Trades reported by members who took part in this vote, dated within
        ``days`` days either side of it. Timing only; no link is implied."""
        has_votes = db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'roll_calls'"
        ).fetchone()
        vote = (
            db.conn.execute("SELECT voted_at FROM roll_calls WHERE id = ?", (roll_call_id,)).fetchone()
            if has_votes
            else None
        )
        if vote is None or not vote[0] or not _ready(db):
            return {"days": days, "members": 0, "total": 0, "trades": []}
        day = vote[0][:10]
        rows = [
            dict(r)
            for r in db.conn.execute(
                f"""
                SELECT mv.politician_id AS id, n.name AS name, mv.position AS position,
                       json_extract(n.payload, '$.party') AS party,
                       json_extract(n.payload, '$.state') AS state, {_TRADE_COLS},
                       CAST(julianday(t.tx_date) - julianday(:day) AS INTEGER) AS days_from_vote
                FROM member_votes mv
                JOIN disclosure_trades t ON t.politician_id = mv.politician_id
                JOIN disclosure_filings f USING (doc_id)
                JOIN nodes n ON n.id = mv.politician_id
                WHERE mv.roll_call_id = :id
                  AND t.tx_date BETWEEN date(:day, :before) AND date(:day, :after)
                ORDER BY ABS(julianday(t.tx_date) - julianday(:day)), t.amount_min DESC, n.name
                """,
                {"id": roll_call_id, "day": day, "before": f"-{days} days", "after": f"+{days} days"},
            )
        ]
        return {"days": days, "members": len({r["id"] for r in rows}), "total": len(rows),
                "trades": rows[:150]}

    @application.get("/politicians/{node_id}/disclosures")
    def politician_disclosures(
        node_id: str,
        db: db_dep,
        trades: int = Query(25, ge=1, le=500),
        holdings: int = Query(500, ge=1, le=2000),
    ) -> dict:
        """One member's reported holdings (latest annual report) and trades,
        newest first. ``coverage`` is false for anyone outside Congress;
        ``unreadable`` lists reports filed on paper, which can only be
        opened as scanned images."""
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
        coverage = bool(filings) or (node is not None and node[0] in ("house", "senate"))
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
