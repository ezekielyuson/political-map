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

    def _map_cycle(db: GraphDB, cycle: int | None) -> tuple[list[int], int | None]:
        has = db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'company_candidates'"
        ).fetchone()
        cycles = (
            [r[0] for r in db.conn.execute(
                "SELECT DISTINCT cycle FROM company_candidates ORDER BY cycle")]
            if has
            else []
        )
        return cycles, (cycle if cycle in cycles else (cycles[-1] if cycles else None))

    def _raised(db: GraphDB, cycle: int, state: str | None = None) -> dict[str, int]:
        """Everything House and Senate candidates in each state raised."""
        has = db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'campaigns'"
        ).fetchone()
        if not has:
            return {}
        where, params = "cycle = ?", [cycle]
        if state:
            where += " AND state = ?"
            params.append(state)
        return dict(
            db.conn.execute(
                f"SELECT state, SUM(receipts) FROM campaigns WHERE {where} GROUP BY state", params
            ).fetchall()
        )

    sides_sql = """SUM(CASE WHEN c.party = 'DEM' THEN c.people + c.pac ELSE 0 END) AS to_dem,
                SUM(CASE WHEN c.party = 'REP' THEN c.people + c.pac ELSE 0 END) AS to_rep"""

    @application.get("/companies/map")
    def companies_map(
        db: db_dep,
        cycle: int | None = None,
        slug: str | None = None,
        sector: str | None = None,
    ) -> dict:
        """Money from large companies' people and PACs to the campaigns of
        House and Senate candidates in each state. With ``slug``, one
        company; with ``sector``, one industry; otherwise all of them.
        ``share`` is that money as a fraction of everything the state's
        candidates raised. Presidential candidates are not tied to a state
        and are reported as ``presidential``."""
        cycles, cycle = _map_cycle(db, cycle)
        if cycle is None:
            return {"cycle": None, "cycles": [], "states": [], "company": None,
                    "sectors": [], "companies": [], "presidential": 0, "home": []}
        where, params = "c.cycle = ? AND c.office != 'P'", [cycle]
        company = None
        if slug:
            company = db.conn.execute(
                "SELECT slug, name, sector FROM companies WHERE slug = ?", (slug,)
            ).fetchone()
            if company is None:
                raise HTTPException(status_code=404, detail=f"unknown company: {slug}")
            where += " AND c.slug = ?"
            params.append(slug)
        elif sector:
            where += " AND co.sector = ?"
            params.append(sector)
        raised = _raised(db, cycle)
        states = [
            dict(r)
            for r in db.conn.execute(
                f"""
                SELECT c.state AS state, SUM(c.people + c.pac) AS amount, SUM(c.people) AS people,
                       SUM(c.pac) AS pac, {sides_sql}, COUNT(DISTINCT c.cand_id) AS candidates,
                       COUNT(DISTINCT c.slug) AS companies
                FROM company_candidates c JOIN companies co USING (slug)
                WHERE {where} GROUP BY c.state
                """,
                params,
            )
        ]
        top: dict[str, dict] = {}
        if not slug:
            for r in db.conn.execute(
                f"""
                SELECT c.state AS state, c.slug AS slug, co.name AS name,
                       SUM(c.people + c.pac) AS amount
                FROM company_candidates c JOIN companies co USING (slug)
                WHERE {where} GROUP BY c.state, c.slug ORDER BY amount DESC
                """,
                params,
            ):
                top.setdefault(r["state"], dict(r))
        for st in states:
            total = raised.get(st["state"], 0)
            st["raised"] = total
            st["share"] = round(st["amount"] / total, 5) if total else None
            st["top"] = top.get(st["state"])
        presidential = db.conn.execute(
            f"""
            SELECT COALESCE(SUM(c.people + c.pac), 0)
            FROM company_candidates c JOIN companies co USING (slug)
            WHERE {where.replace("c.office != 'P'", "c.office = 'P'")}
            """,
            params,
        ).fetchone()[0]
        home = (
            [dict(r) for r in db.conn.execute(
                "SELECT state, amount, donors FROM company_home WHERE slug = ? AND cycle = ? "
                "ORDER BY amount DESC", (slug, cycle))]
            if slug
            else []
        )
        return {
            "cycle": cycle,
            "cycles": cycles,
            "company": dict(company) if company else None,
            "sector": sector if not slug else None,
            "sectors": [r[0] for r in db.conn.execute(
                "SELECT DISTINCT sector FROM companies ORDER BY sector")],
            "companies": [dict(r) for r in db.conn.execute(
                "SELECT slug, name FROM companies ORDER BY name")],
            "states": sorted(states, key=lambda s: -s["amount"]),
            "presidential": presidential,
            "home": home,
        }

    @application.get("/companies/states/{code}")
    def companies_in_state(code: str, db: db_dep, cycle: int | None = None) -> dict:
        """Which companies put the most into one state's House and Senate
        campaigns, and which candidates received the most company money."""
        code = code.upper()
        cycles, cycle = _map_cycle(db, cycle)
        if cycle is None:
            return {"state": code, "cycle": None, "total": 0, "raised": 0, "companies": [],
                    "candidates": []}
        args = (cycle, code)
        companies = [
            dict(r)
            for r in db.conn.execute(
                f"""
                SELECT c.slug AS slug, co.name AS name, co.sector AS sector,
                       SUM(c.people + c.pac) AS amount, SUM(c.people) AS people,
                       SUM(c.pac) AS pac, {sides_sql}, COUNT(*) AS candidates
                FROM company_candidates c JOIN companies co USING (slug)
                WHERE c.cycle = ? AND c.state = ? AND c.office != 'P'
                GROUP BY c.slug ORDER BY amount DESC
                """,
                args,
            )
        ]
        receipts = {}
        if _raised(db, cycle, code):
            receipts = {
                r["cand_id"]: dict(r)
                for r in db.conn.execute(
                    "SELECT cand_id, receipts, politician_id FROM campaigns "
                    "WHERE cycle = ? AND state = ?", args)
            }
        candidates = []
        for r in db.conn.execute(
            """
            SELECT cand_id, name, party, office, district, SUM(people + pac) AS amount,
                   SUM(people) AS people, SUM(pac) AS pac, COUNT(*) AS companies
            FROM company_candidates WHERE cycle = ? AND state = ? AND office != 'P'
            GROUP BY cand_id ORDER BY amount DESC LIMIT 25
            """,
            args,
        ):
            row = dict(r)
            mine = receipts.get(row["cand_id"], {})
            row["receipts"] = mine.get("receipts")
            row["politician_id"] = mine.get("politician_id")
            row["share"] = (
                round(row["amount"] / mine["receipts"], 5) if mine.get("receipts") else None
            )
            row["top"] = [
                dict(t)
                for t in db.conn.execute(
                    """
                    SELECT c.slug AS slug, co.name AS name, c.people + c.pac AS amount
                    FROM company_candidates c JOIN companies co USING (slug)
                    WHERE c.cycle = ? AND c.cand_id = ? ORDER BY amount DESC LIMIT 3
                    """,
                    (cycle, row["cand_id"]),
                )
            ]
            candidates.append(row)
        total = sum(c["amount"] for c in companies)
        raised = _raised(db, cycle, code).get(code, 0)
        return {
            "state": code, "cycle": cycle, "cycles": cycles, "total": total, "raised": raised,
            "share": round(total / raised, 5) if raised else None,
            "companies": companies[:40], "companies_total": len(companies),
            "candidates": candidates,
        }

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
