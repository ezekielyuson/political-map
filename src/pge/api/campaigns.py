"""Campaign finance endpoints: what candidates raised and spent, and what
outside groups spent for or against them. Money is returned in cents."""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query

from pge.graph.db import GraphDB

_SOURCES = ("small_individual", "large_individual", "pac", "party_committee", "self_funded")
_OUTSIDE = """
    LEFT JOIN (
        SELECT cand_id, cycle, SUM(support) AS outside_support, SUM(oppose) AS outside_oppose
        FROM outside_spending GROUP BY cand_id, cycle
    ) o USING (cand_id, cycle)
"""
_SORTS = {
    "receipts": "c.receipts DESC",
    "spent": "c.disbursements DESC",
    "cash": "c.cash_on_hand DESC",
    "outside": "(COALESCE(o.outside_support, 0) + COALESCE(o.outside_oppose, 0)) DESC",
    "opposed": "COALESCE(o.outside_oppose, 0) DESC",
    "self": "c.self_funded DESC",
    # Share of receipts from gifts of $200 or less, among campaigns big
    # enough for a share to mean something.
    "small_share": "(c.receipts >= 50000000) DESC, "
    "CAST(c.small_individual AS REAL) / MAX(c.receipts, 1) DESC",
}


def _campaign(row) -> dict:
    d = dict(row)
    d["outside_support"] = d.get("outside_support") or 0
    d["outside_oppose"] = d.get("outside_oppose") or 0
    # Whatever is left: transfers from the candidate's other committees,
    # bank loans, refunds and interest.
    d["other"] = max(0, d["receipts"] - sum(d[k] for k in _SOURCES))
    return d


def _has_data(db: GraphDB) -> bool:
    return (
        db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'campaigns'"
        ).fetchone()
        is not None
    )


def _cycles(db: GraphDB) -> list[int]:
    return [r[0] for r in db.conn.execute("SELECT DISTINCT cycle FROM campaigns ORDER BY cycle")]


def _pick_cycle(db: GraphDB, cycle: int | None) -> tuple[list[int], int | None]:
    cycles = _cycles(db) if _has_data(db) else []
    if not cycles:
        return [], None
    return cycles, cycle if cycle in cycles else cycles[-1]


def _spenders(db: GraphDB, cand_id: str, cycle: int, limit: int = 12) -> list[dict]:
    return [
        dict(r)
        for r in db.conn.execute(
            """
            SELECT spender_id, spender_name, support, oppose
            FROM outside_spending WHERE cand_id = ? AND cycle = ?
            ORDER BY support + oppose DESC LIMIT ?
            """,
            (cand_id, cycle, limit),
        )
    ]


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/campaigns")
    def list_campaigns(
        db: db_dep,
        cycle: Annotated[int | None, Query(description="Even year ending the cycle.")] = None,
        state: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
        office: Annotated[str | None, Query(pattern="^[HS]$")] = None,
        q: Annotated[str | None, Query(description="Substring of the candidate's name.")] = None,
        sort: Annotated[str, Query()] = "receipts",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """Candidates in a cycle with what they raised, where it came from,
        and outside spending for and against them."""
        cycles, cycle = _pick_cycle(db, cycle)
        if cycle is None:
            return {"cycles": [], "cycle": None, "total": 0, "campaigns": []}
        if sort not in _SORTS:
            raise HTTPException(status_code=400, detail=f"sort must be one of {sorted(_SORTS)}")
        where, params = ["c.cycle = ?"], [cycle]
        if state:
            where.append("c.state = ?")
            params.append(state.upper())
        if office:
            where.append("c.office = ?")
            params.append(office)
        if q:
            where.append("c.name LIKE ?")
            params.append(f"%{q}%")
        clause = " AND ".join(where)
        total = db.conn.execute(
            f"SELECT COUNT(*) FROM campaigns c WHERE {clause}", params
        ).fetchone()[0]
        rows = db.conn.execute(
            f"SELECT c.*, o.outside_support, o.outside_oppose FROM campaigns c {_OUTSIDE} "
            f"WHERE {clause} ORDER BY {_SORTS[sort]}, c.cand_id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return {
            "cycles": cycles,
            "cycle": cycle,
            "total": total,
            "limit": limit,
            "offset": offset,
            "campaigns": [_campaign(r) for r in rows],
        }

    @application.get("/campaigns/overview")
    def campaigns_overview(db: db_dep, cycle: int | None = None) -> dict:
        """Totals for a cycle, the costliest contests and the biggest
        outside spenders.

        A contest is a House district or a state's Senate candidates. The
        FEC file lists everyone raising money in the cycle, so a Senate
        contest can include a senator whose own election is years away.
        """
        cycles, cycle = _pick_cycle(db, cycle)
        if cycle is None:
            return {"cycles": [], "cycle": None}
        totals = dict(
            db.conn.execute(
                """
                SELECT COUNT(*) AS candidates, SUM(receipts) AS receipts,
                       SUM(disbursements) AS disbursements,
                       SUM(small_individual) AS small_individual,
                       SUM(large_individual) AS large_individual, SUM(pac) AS pac,
                       SUM(party_committee) AS party_committee,
                       SUM(self_funded) AS self_funded, MAX(coverage_end) AS coverage_end
                FROM campaigns WHERE cycle = ?
                """,
                (cycle,),
            ).fetchone()
        )
        totals["other"] = max(0, totals["receipts"] - sum(totals[k] for k in _SOURCES))
        outside = db.conn.execute(
            "SELECT SUM(support), SUM(oppose) FROM outside_spending WHERE cycle = ?", (cycle,)
        ).fetchone()
        totals["outside_support"], totals["outside_oppose"] = outside[0] or 0, outside[1] or 0

        contests = [
            dict(r)
            for r in db.conn.execute(
                f"""
                SELECT c.state, c.office, c.district, COUNT(*) AS candidates,
                       SUM(c.receipts) AS receipts,
                       SUM(COALESCE(o.outside_support, 0) + COALESCE(o.outside_oppose, 0))
                           AS outside
                FROM campaigns c {_OUTSIDE}
                WHERE c.cycle = ? GROUP BY c.state, c.office, c.district
                ORDER BY SUM(c.receipts) + SUM(COALESCE(o.outside_support, 0)
                         + COALESCE(o.outside_oppose, 0)) DESC
                LIMIT 15
                """,
                (cycle,),
            )
        ]
        spenders = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT spender_id, MAX(spender_name) AS spender_name, SUM(support) AS support,
                       SUM(oppose) AS oppose, COUNT(*) AS candidates
                FROM outside_spending WHERE cycle = ?
                GROUP BY spender_id ORDER BY SUM(support + oppose) DESC LIMIT 15
                """,
                (cycle,),
            )
        ]
        by_state = [
            dict(r)
            for r in db.conn.execute(
                f"""
                SELECT c.state, SUM(c.receipts) AS receipts,
                       SUM(COALESCE(o.outside_support, 0) + COALESCE(o.outside_oppose, 0))
                           AS outside
                FROM campaigns c {_OUTSIDE} WHERE c.cycle = ? GROUP BY c.state
                """,
                (cycle,),
            )
        ]
        source = db.conn.execute(
            "SELECT source_url FROM campaigns WHERE cycle = ? LIMIT 1", (cycle,)
        ).fetchone()
        return {
            "cycles": cycles,
            "cycle": cycle,
            "totals": totals,
            "contests": contests,
            "spenders": spenders,
            "states": by_state,
            "source_url": source[0] if source else None,
        }

    @application.get("/campaigns/{cand_id}")
    def read_campaign(cand_id: str, db: db_dep) -> dict:
        """One candidate across every cycle on record, newest first, with
        the groups that spent the most for or against them."""
        rows = (
            db.conn.execute(
                f"SELECT c.*, o.outside_support, o.outside_oppose FROM campaigns c {_OUTSIDE} "
                "WHERE c.cand_id = ? ORDER BY c.cycle DESC",
                (cand_id,),
            ).fetchall()
            if _has_data(db)
            else []
        )
        if not rows:
            raise HTTPException(status_code=404, detail=f"unknown candidate: {cand_id}")
        cycles = []
        for r in rows:
            c = _campaign(r)
            c["spenders"] = _spenders(db, cand_id, c["cycle"])
            c["opponents"] = [
                _campaign(x)
                for x in db.conn.execute(
                    f"SELECT c.*, o.outside_support, o.outside_oppose FROM campaigns c {_OUTSIDE} "
                    "WHERE c.cycle = ? AND c.state = ? AND c.office = ? "
                    "AND COALESCE(c.district, '') = ? AND c.cand_id != ? "
                    "ORDER BY c.receipts DESC LIMIT 8",
                    (c["cycle"], c["state"], c["office"], c["district"] or "", cand_id),
                )
            ]
            cycles.append(c)
        return {"cand_id": cand_id, "name": cycles[0]["name"], "cycles": cycles}

    @application.get("/states/{code}/campaigns")
    def state_campaigns(
        code: str, db: db_dep, cycle: int | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 8
    ) -> dict:
        """The best-funded candidates in a state for a cycle."""
        cycles, cycle = _pick_cycle(db, cycle)
        if cycle is None:
            return {"cycles": [], "cycle": None, "campaigns": [], "total": 0}
        state = code.upper()
        rows = db.conn.execute(
            f"SELECT c.*, o.outside_support, o.outside_oppose FROM campaigns c {_OUTSIDE} "
            "WHERE c.cycle = ? AND c.state = ? ORDER BY c.receipts DESC LIMIT ?",
            (cycle, state, limit),
        ).fetchall()
        agg = db.conn.execute(
            f"""
            SELECT COUNT(*), SUM(c.receipts),
                   SUM(COALESCE(o.outside_support, 0) + COALESCE(o.outside_oppose, 0))
            FROM campaigns c {_OUTSIDE} WHERE c.cycle = ? AND c.state = ?
            """,
            (cycle, state),
        ).fetchone()
        return {
            "cycles": cycles,
            "cycle": cycle,
            "state": state,
            "total": agg[0],
            "receipts": agg[1] or 0,
            "outside": agg[2] or 0,
            "campaigns": [_campaign(r) for r in rows],
        }

    @application.get("/politicians/{politician_id}/campaigns")
    def politician_campaigns(politician_id: str, db: db_dep) -> dict:
        """A member's campaigns, newest first. Empty for officials who do
        not file with the FEC (governors, state legislators, mayors)."""
        if not _has_data(db):
            return {"campaigns": []}
        rows = db.conn.execute(
            f"SELECT c.*, o.outside_support, o.outside_oppose FROM campaigns c {_OUTSIDE} "
            "WHERE c.politician_id = ? ORDER BY c.cycle DESC, c.receipts DESC",
            (politician_id,),
        ).fetchall()
        out = []
        for r in rows:
            c = _campaign(r)
            c["spenders"] = _spenders(db, c["cand_id"], c["cycle"], limit=6)
            out.append(c)
        return {"campaigns": out}
