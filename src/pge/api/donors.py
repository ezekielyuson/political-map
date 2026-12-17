"""The biggest individual donors: people who gave $1 million or more to
federal committees in a two-year cycle. Money is returned in cents."""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query

from pge.graph.db import GraphDB

_SORTS = {
    "total": "total DESC",
    "dem": "to_dem DESC",
    "rep": "to_rep DESC",
    "name": "name ASC",
}
_LEANS = {
    "dem": "to_dem * 100 >= total * 85",
    "rep": "to_rep * 100 >= total * 85",
    "mixed": "to_dem * 100 < total * 85 AND to_rep * 100 < total * 85",
}


def _cycles(db: GraphDB) -> list[int]:
    exists = db.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'donors'"
    ).fetchone()
    if not exists:
        return []
    return [r[0] for r in db.conn.execute("SELECT DISTINCT cycle FROM donors ORDER BY cycle")]


def _pick_cycle(db: GraphDB, cycle: int | None) -> tuple[list[int], int | None]:
    cycles = _cycles(db)
    if not cycles:
        return [], None
    return cycles, cycle if cycle in cycles else cycles[-1]


def _backed(db: GraphDB, cmte_id: str, cycle: int, limit: int = 6) -> list[dict]:
    """Candidates a committee spent the most for or against, when the
    campaign tables hold its independent spending."""
    try:
        rows = db.conn.execute(
            """
            SELECT o.cand_id, c.name, c.party, c.office, c.state, c.district,
                   o.support, o.oppose
            FROM outside_spending o JOIN campaigns c USING (cand_id, cycle)
            WHERE o.spender_id = ? AND o.cycle = ?
            ORDER BY o.support + o.oppose DESC LIMIT ?
            """,
            (cmte_id, cycle, limit),
        )
        return [dict(r) for r in rows]
    except Exception:  # campaign tables not loaded
        return []


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/donors")
    def list_donors(
        db: db_dep,
        cycle: int | None = None,
        q: str | None = None,
        state: str | None = None,
        lean: str | None = Query(None, pattern="^(dem|rep|mixed)$"),
        sort: str = Query("total", pattern="^(total|dem|rep|name)$"),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ) -> dict:
        """People who gave $1 million or more in a cycle, with the split of
        their money by the side the receiving committees work for."""
        cycles, cycle = _pick_cycle(db, cycle)
        if cycle is None:
            return {"cycles": [], "cycle": None, "total": 0, "donors": []}
        where, params = ["cycle = ?"], [cycle]
        if q:
            where.append("(name LIKE ? OR employer LIKE ?)")
            params += [f"%{q.strip()}%"] * 2
        if state:
            where.append("state = ?")
            params.append(state.upper())
        if lean:
            where.append(_LEANS[lean])
        clause = " AND ".join(where)
        total = db.conn.execute(f"SELECT COUNT(*) FROM donors WHERE {clause}", params).fetchone()[0]
        rows = db.conn.execute(
            f"SELECT * FROM donors WHERE {clause} ORDER BY {_SORTS[sort]}, donor_id "
            "LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
        return {"cycles": cycles, "cycle": cycle, "total": total, "donors": [dict(r) for r in rows]}

    @application.get("/donors/overview")
    def donors_overview(db: db_dep, cycle: int | None = None) -> dict:
        """Totals for a cycle and the committees that took in the most."""
        cycles, cycle = _pick_cycle(db, cycle)
        if cycle is None:
            return {"cycles": [], "cycle": None, "totals": None, "committees": []}
        totals = db.conn.execute(
            """
            SELECT COUNT(*) AS donors, SUM(total) AS total, SUM(to_dem) AS to_dem,
                   SUM(to_rep) AS to_rep, SUM(to_unknown) AS to_unknown
            FROM donors WHERE cycle = ?
            """,
            (cycle,),
        ).fetchone()
        committees = db.conn.execute(
            """
            SELECT cmte_id, cmte_name, cmte_kind, lean, lean_basis,
                   SUM(amount) AS amount, COUNT(*) AS donors
            FROM donor_gifts WHERE cycle = ?
            GROUP BY cmte_id ORDER BY amount DESC LIMIT 15
            """,
            (cycle,),
        )
        return {
            "cycles": cycles,
            "cycle": cycle,
            "totals": dict(totals),
            "committees": [dict(r) for r in committees],
        }

    @application.get("/donors/{donor_id}")
    def get_donor(donor_id: str, db: db_dep) -> dict:
        """One donor: every committee they funded in each cycle, and the
        candidates those committees then spent for or against."""
        if not _cycles(db):
            raise HTTPException(status_code=404, detail="donor not found")
        rows = db.conn.execute(
            "SELECT * FROM donors WHERE donor_id = ? ORDER BY cycle DESC", (donor_id,)
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="donor not found")
        out = []
        for row in rows:
            d = dict(row)
            d["gifts"] = [
                {**dict(g), "backed": _backed(db, g["cmte_id"], d["cycle"])}
                for g in db.conn.execute(
                    """
                    SELECT cmte_id, cmte_name, cmte_kind, lean, lean_basis, amount, gifts
                    FROM donor_gifts WHERE donor_id = ? AND cycle = ?
                    ORDER BY amount DESC
                    """,
                    (donor_id, d["cycle"]),
                )
            ]
            out.append(d)
        return {"donor_id": donor_id, "name": out[0]["name"], "cycles": out}
