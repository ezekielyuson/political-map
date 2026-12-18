"""Who the major outlets are writing about, and whether that is rising or
fading. Built from the mentions recorded by ``pge scan news``."""

from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, Query

from pge.graph.db import GraphDB


def _has_news(db: GraphDB) -> bool:
    return (
        db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'news_executives'"
        ).fetchone()
        is not None
    )


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/news/heat")
    def news_heat(db: db_dep, days: int = Query(14, ge=2, le=90)) -> dict:
        """Every member of Congress, governor, and the President and Vice
        President, with the number of articles naming them in the latest
        ``days`` days and in the ``days`` before that. ``chamber`` is
        house, senate, governor, president or vice_president."""
        span = (
            db.conn.execute("SELECT MIN(published), MAX(published) FROM news_mentions").fetchone()
            if _has_news(db)
            else (None, None)
        )
        if span[0] is None:
            return {"first_date": None, "last_date": None, "days": days, "has_prior": False,
                    "outlets": [], "members": []}
        first, last = date.fromisoformat(span[0]), date.fromisoformat(span[1])
        recent_from = (last - timedelta(days=days - 1)).isoformat()
        prior_from = (last - timedelta(days=2 * days - 1)).isoformat()
        counts = {
            r["politician_id"]: dict(r)
            for r in db.conn.execute(
                """
                SELECT politician_id,
                       SUM(published >= :recent) AS recent,
                       SUM(published >= :prior AND published < :recent) AS prior,
                       COUNT(DISTINCT CASE WHEN published >= :recent THEN outlet END) AS outlets
                FROM news_mentions WHERE published >= :prior GROUP BY politician_id
                """,
                {"recent": recent_from, "prior": prior_from},
            )
        }
        members = []
        for r in db.conn.execute(
            """
            SELECT id, name, json_extract(payload, '$.party') AS party,
                   json_extract(payload, '$.state') AS state,
                   json_extract(payload, '$.chamber') AS chamber
            FROM nodes
            WHERE kind = 'Politician' AND json_extract(payload, '$.chamber') IN ('house', 'senate')
              AND id NOT IN (SELECT politician_id FROM news_executives)
            UNION ALL
            SELECT politician_id, name, party, state, office FROM news_executives
            ORDER BY name
            """
        ):
            c = counts.get(r["id"], {})
            members.append({**dict(r), "recent": c.get("recent", 0), "prior": c.get("prior", 0),
                            "outlets": c.get("outlets", 0)})
        outlets = [
            dict(r)
            for r in db.conn.execute(
                "SELECT outlet, COUNT(DISTINCT link) AS articles, COUNT(*) AS mentions "
                "FROM news_mentions WHERE published >= ? GROUP BY outlet ORDER BY mentions DESC",
                (recent_from,),
            )
        ]
        return {
            "first_date": first.isoformat(),
            "last_date": last.isoformat(),
            "days": days,
            # Rising and fading mean nothing until both windows are covered.
            "has_prior": first <= last - timedelta(days=2 * days - 1),
            "outlets": outlets,
            "members": members,
        }

    @application.get("/politicians/{node_id}/news")
    def politician_news(
        node_id: str, db: db_dep, limit: int = Query(15, ge=1, le=100)
    ) -> dict:
        """Recent articles naming one member, newest first."""
        if not _has_news(db):
            return {"total": 0, "articles": []}
        total = db.conn.execute(
            "SELECT COUNT(*) FROM news_mentions WHERE politician_id = ?", (node_id,)
        ).fetchone()[0]
        rows = db.conn.execute(
            "SELECT link, outlet, published, title FROM news_mentions WHERE politician_id = ? "
            "ORDER BY published DESC, outlet LIMIT ?",
            (node_id, limit),
        )
        return {"total": total, "articles": [dict(r) for r in rows]}
