"""How the people at large companies give, and the companies' own PACs.
Money is returned in cents."""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query

from pge.graph.db import GraphDB

_GROUPS = ("exec", "staff", "pac")
_ZERO = {
    "donors": 0, "donors_dem": 0, "donors_rep": 0, "gifts": 0,
    "to_dem": 0, "to_rep": 0, "to_unknown": 0,
}
# Below these, a lean is too thin to rank.
MIN_PEOPLE = 20
MIN_PAC_MONEY = 2_500_000  # cents


def _cycles(db: GraphDB) -> list[int]:
    exists = db.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'company_giving'"
    ).fetchone()
    if not exists:
        return []
    return [
        r[0] for r in db.conn.execute("SELECT DISTINCT cycle FROM company_giving ORDER BY cycle")
    ]


def _lean(dem: int, rep: int, minimum: int) -> float | None:
    """-1 (all on the Democratic side) to +1 (all on the Republican side)."""
    if dem + rep < minimum:
        return None
    return round((rep - dem) / (dem + rep), 4)


def _groups(db: GraphDB, cycle: int, slug: str | None = None) -> dict[str, dict[str, dict]]:
    where, params = "cycle = ?", [cycle]
    if slug:
        where += " AND slug = ?"
        params.append(slug)
    out: dict[str, dict[str, dict]] = {}
    for r in db.conn.execute(f"SELECT * FROM company_giving WHERE {where}", params):
        d = dict(r)
        out.setdefault(d.pop("slug"), {})[d.pop("grp")] = {k: d[k] for k in _ZERO}
    return out


def _company(row, groups: dict[str, dict]) -> dict:
    g = {name: groups.get(name, dict(_ZERO)) for name in _GROUPS}
    people = {k: g["exec"][k] + g["staff"][k] for k in _ZERO}
    for name, part in (("people", people), *g.items()):
        part["total"] = part["to_dem"] + part["to_rep"] + part["to_unknown"]
        # People are placed by head count, so one large donor cannot move a
        # whole company; a PAC is one giver, so it is placed by dollars.
        part["lean"] = (
            _lean(part["to_dem"], part["to_rep"], MIN_PAC_MONEY)
            if name == "pac"
            else _lean(part["donors_dem"], part["donors_rep"], MIN_PEOPLE)
        )
    return {**dict(row), "people": people, "executives": g["exec"], "staff": g["staff"],
            "pac": g["pac"]}


def register(application: FastAPI, get_db: Callable[[], Iterator[GraphDB]]) -> None:
    db_dep = Annotated[GraphDB, Depends(get_db)]

    @application.get("/companies")
    def list_companies(
        db: db_dep,
        cycle: int | None = None,
        sector: str | None = None,
        sort: str = Query("total", pattern="^(total|dem|rep|pac|name)$"),
    ) -> dict:
        """Every company in the registry with the split of its people's
        giving and its PAC's giving."""
        cycles = _cycles(db)
        if not cycles:
            return {"cycles": [], "cycle": None, "sectors": [], "companies": []}
        cycle = cycle if cycle in cycles else cycles[-1]
        groups = _groups(db, cycle)
        rows = db.conn.execute("SELECT * FROM companies ORDER BY name").fetchall()
        sectors = sorted({r["sector"] for r in rows})
        companies = [
            _company(r, groups.get(r["slug"], {}))
            for r in rows
            if not sector or r["sector"] == sector
        ]
        companies = [c for c in companies if c["people"]["total"] > 0 or c["pac"]["total"] > 0]
        keys = {
            "total": lambda c: -c["staff"]["total"],
            "pac": lambda c: -c["pac"]["total"],
            "name": lambda c: c["name"].lower(),
            # Companies too small to rank go last either way.
            "dem": lambda c: (c["staff"]["lean"] is None, c["staff"]["lean"] or 0),
            "rep": lambda c: (c["staff"]["lean"] is None, -(c["staff"]["lean"] or 0)),
        }
        companies.sort(key=keys[sort])
        return {"cycles": cycles, "cycle": cycle, "sectors": sectors, "companies": companies}

    @application.get("/companies/{slug}")
    def get_company(slug: str, db: db_dep) -> dict:
        """One company, cycle by cycle: who its people and PAC gave to."""
        cycles = _cycles(db)
        row = (
            db.conn.execute("SELECT * FROM companies WHERE slug = ?", (slug,)).fetchone()
            if cycles
            else None
        )
        if row is None:
            raise HTTPException(status_code=404, detail="company not found")
        out = []
        for cycle in reversed(cycles):
            groups = _groups(db, cycle, slug).get(slug)
            if not groups:
                continue
            entry = _company(row, groups)
            recipients: dict[str, list[dict]] = {g: [] for g in _GROUPS}
            for r in db.conn.execute(
                """
                SELECT grp, recipient_id, name, kind, lean, amount, gifts
                FROM company_recipients WHERE slug = ? AND cycle = ? ORDER BY amount DESC
                """,
                (slug, cycle),
            ):
                d = dict(r)
                recipients[d.pop("grp")].append(d)
            donors = [
                dict(r)
                for r in db.conn.execute(
                    """
                    SELECT d.donor_id, d.name, d.occupation, d.total, d.to_dem, d.to_rep,
                           d.to_unknown
                    FROM company_donors cd JOIN donors d USING (donor_id, cycle)
                    WHERE cd.slug = ? AND cd.cycle = ? ORDER BY d.total DESC
                    """,
                    (slug, cycle),
                )
            ]
            out.append({"cycle": cycle, **{k: entry[k] for k in ("people", "executives", "staff",
                        "pac")}, "recipients": recipients, "big_donors": donors})
        return {"slug": slug, "name": row["name"], "sector": row["sector"], "cycles": out}
