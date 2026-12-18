"""FastAPI app exposing read-only graph queries.

No auth -- per spec, this is local-dev only. ``create_app(db_path=...)`` lets
tests construct an isolated app pointed at a tmp DB.

Endpoints:

* ``GET /health``                       -- liveness ping with DB row counts.
* ``GET /nodes/{id}``                   -- single node, alias-resolved.
* ``GET /nodes/{id}/neighbors``         -- bounded BFS subgraph.
* ``GET /paths?from_=&to_=&max_depth=&max_paths=`` -- paths between two nodes.

Why ``from_`` / ``to_``? ``from`` is a Python keyword. FastAPI's ``Query(alias=...)``
maps the URL parameter ``from`` to the python ``from_`` argument; same for ``to``.

We deliberately do **not** use ``from __future__ import annotations`` here.
FastAPI inspects function signatures at decoration time to build its dependency
graph; with PEP 563 annotations FastAPI sees ``Annotated[GraphDB, Depends(...)]``
as a string and fails to resolve ``Depends``, which silently turns it into
a query parameter and 422s every request.
"""

import json
import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from pge.api import bills, campaigns, companies, disclosures, donors, news
from pge.graph.db import DEFAULT_DB_PATH, GraphDB
from pge.graph.queries import (
    NodeView,
    PathsView,
    Subgraph,
    edges_between,
    find_paths,
    get_node,
    list_nodes,
    neighbors,
)


def _resolve_db_path() -> Path:
    """Honor ``PGE_DB_PATH`` env var, falling back to ``DEFAULT_DB_PATH``."""
    return Path(os.environ.get("PGE_DB_PATH", str(DEFAULT_DB_PATH)))


def create_app(db_path: Path | None = None) -> FastAPI:
    """Construct the FastAPI app with an explicit DB path.

    The default factory uses ``PGE_DB_PATH`` (or ``data/pge.db``); tests can
    bypass it by passing ``db_path=tmp_path/...``.
    """
    db_path = Path(db_path) if db_path is not None else _resolve_db_path()
    # Set on hosts with a read-only filesystem, where the database is built
    # at deploy time and shipped with the code.
    readonly = os.environ.get("PGE_DB_READONLY", "") not in ("", "0")

    application = FastAPI(
        title="Political Graph Engine",
        version="0.1.0",
        description="Local-dev API over the PGE relationship graph.",
    )

    # The API is read-only and serves public political data, so wide-open
    # CORS is fine. If you ever add write endpoints, lock this down to your
    # frontend's origin via ``allow_origins=[...]`` instead.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    def get_db() -> Iterator[GraphDB]:
        if not db_path.exists():
            raise HTTPException(
                status_code=503,
                detail=f"no database at {db_path}; run `pge db init` first",
            )
        with GraphDB.open(db_path, readonly=readonly) as db:
            yield db

    @application.get("/")
    def index() -> dict:
        """Directory of available endpoints. Cheap, no DB hit -- so it works
        even when ``/data`` is empty or the volume hasn't mounted yet."""
        return {
            "service": "Political Graph Engine",
            "version": "0.1.0",
            "endpoints": {
                "health": "/health",
                "docs": "/docs",
                "openapi": "/openapi.json",
                "node": "/nodes/{id}",
                "neighbors": "/nodes/{id}/neighbors?depth=1",
                "paths": "/paths?from=<id>&to=<id>&max_depth=3",
                "edges_between": "/edges-between?a=<id>&b=<id>",
                "map_states": "/map/states",
                "state": "/states/{code}",
                "state_votes": "/states/{code}/votes",
                "state_officials": "/states/{code}/officials",
                "votes": "/votes?chamber=&category=&measure=",
                "vote": "/votes/{id}",
                "bills": "/bills",
                "presidential_results": "/elections/president",
                "politician_votes": "/politicians/{id}/votes",
                "campaigns": "/campaigns?cycle=&state=&office=&sort=",
                "campaigns_overview": "/campaigns/overview?cycle=",
                "campaign": "/campaigns/{cand_id}",
                "state_campaigns": "/states/{code}/campaigns",
                "politician_campaigns": "/politicians/{id}/campaigns",
                "donors": "/donors?cycle=&q=&state=&lean=&sort=",
                "donors_overview": "/donors/overview?cycle=",
                "donor": "/donors/{donor_id}",
                "companies": "/companies?cycle=&sector=&sort=",
                "company": "/companies/{slug}",
                "news_heat": "/news/heat?days=",
                "politician_disclosures": "/politicians/{id}/disclosures",
                "trades": "/trades",
                "vote_trades": "/votes/{id}/trades?days=",
                "politician_news": "/politicians/{id}/news",
            },
        }

    @application.get("/health")
    def health(db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        return {"ok": True, **db.stats()}

    @application.get("/nodes")
    def search_nodes(
        db: Annotated[GraphDB, Depends(get_db)],
        kind: Annotated[str | None, Query(description="Node kind filter (e.g. 'Politician').")] = None,
        q: Annotated[str | None, Query(description="Case-insensitive substring match on name.")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """Browse / search nodes by kind and/or name."""
        return {
            "nodes": list_nodes(db, kind=kind, q=q, limit=limit, offset=offset),
            "limit": limit,
            "offset": offset,
        }

    @application.get("/nodes/{node_id}", response_model=NodeView)
    def read_node(
        node_id: str, db: Annotated[GraphDB, Depends(get_db)]
    ) -> NodeView:
        node = get_node(db, node_id)
        if node is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {node_id}")
        return node

    @application.get("/nodes/{node_id}/neighbors", response_model=Subgraph)
    def read_neighbors(
        node_id: str,
        db: Annotated[GraphDB, Depends(get_db)],
        depth: Annotated[int, Query(ge=1, le=4)] = 1,
        edge_kind: Annotated[list[str] | None, Query()] = None,
        node_kind: Annotated[list[str] | None, Query()] = None,
        evidence_type: Annotated[list[str] | None, Query()] = None,
        edge_limit: Annotated[int, Query(ge=1, le=10000)] = 1000,
    ) -> Subgraph:
        # Verify the source node exists -- avoids returning an empty subgraph
        # silently when the id is misspelled.
        if get_node(db, node_id) is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {node_id}")
        return neighbors(
            db,
            node_id,
            depth=depth,
            edge_kinds=edge_kind,
            node_kinds=node_kind,
            evidence_types=evidence_type,
            edge_limit=edge_limit,
        )

    @application.get("/paths", response_model=PathsView)
    def read_paths(
        db: Annotated[GraphDB, Depends(get_db)],
        from_: Annotated[str, Query(alias="from")],
        to: Annotated[str, Query()],
        max_depth: Annotated[int, Query(ge=1, le=5)] = 3,
        max_paths: Annotated[int, Query(ge=1, le=50)] = 10,
        edge_kind: Annotated[list[str] | None, Query()] = None,
        evidence_type: Annotated[list[str] | None, Query()] = None,
    ) -> PathsView:
        if get_node(db, from_) is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {from_}")
        if get_node(db, to) is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {to}")
        return find_paths(
            db,
            from_,
            to,
            max_depth=max_depth,
            max_paths=max_paths,
            edge_kinds=edge_kind,
            evidence_types=evidence_type,
        )

    @application.get("/map/politicians")
    def map_politicians(
        db: Annotated[GraphDB, Depends(get_db)],
        chamber: Annotated[str | None, Query()] = None,
        party: Annotated[str | None, Query()] = None,
    ) -> dict:
        """Compact list of all geolocated politicians, for the map view.

        Returns only the fields the map needs (id, name, party, state,
        chamber, lat, lng) to keep the payload small enough to send all
        ~535 in one request. Filters: ``chamber=house|senate``, ``party``."""
        clauses = ["kind = 'Politician'"]
        params: list[Any] = []
        rows = db.conn.execute(
            f"SELECT id, name, payload FROM nodes WHERE {' AND '.join(clauses)}",
            params,
        ).fetchall()
        out: list[dict] = []
        for row in rows:
            attrs = json.loads(row["payload"])
            if attrs.get("latitude") is None or attrs.get("longitude") is None:
                continue
            if chamber and attrs.get("chamber") != chamber:
                continue
            if party and attrs.get("party") != party:
                continue
            out.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "party": attrs.get("party"),
                    "state": attrs.get("state"),
                    "chamber": attrs.get("chamber"),
                    "district": attrs.get("district"),
                    "latitude": attrs.get("latitude"),
                    "longitude": attrs.get("longitude"),
                }
            )
        return {"politicians": out}

    @application.get("/map/connections/{node_id}")
    def map_connections(
        node_id: str,
        db: Annotated[GraphDB, Depends(get_db)],
        depth: Annotated[int, Query(ge=1, le=3)] = 2,
    ) -> dict:
        """Companies connected to a politician via Donation -> PAC -> parent
        BusinessPartnership. Returns a flat list of {company, pacs, total_cents}
        ready for arc-drawing on the map."""
        canonical = get_node(db, node_id)
        if canonical is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {node_id}")

        # Donation -> PAC -> parent Company, by direct joins. A bounded
        # neighborhood walk doesn't work here: each PAC donates to hundreds
        # of politicians, so the edge cap is hit before the PAC -> Company
        # edges are reached.
        rows = db.conn.execute(
            """
            SELECT d.src_id AS pac_id, bp.src_id AS company_id,
                   SUM(json_extract(d.payload, '$.amount_cents')) AS cents
            FROM edges d
            JOIN edges bp ON bp.kind = 'BusinessPartnership' AND bp.dst_id = d.src_id
            WHERE d.kind = 'Donation' AND d.dst_id = ?
            GROUP BY d.src_id, bp.src_id
            """,
            (canonical.id,),
        ).fetchall()
        pol_pac_amounts = {r["pac_id"]: int(r["cents"] or 0) for r in rows}
        pac_to_company = {r["pac_id"]: r["company_id"] for r in rows}
        nodes_by_id: dict[str, NodeView] = {}
        for node_id_ in {*pol_pac_amounts, *pac_to_company.values()}:
            node = get_node(db, node_id_)
            if node is not None:
                nodes_by_id[node_id_] = node

        # Step 3: aggregate by company.
        company_aggregate: dict[str, dict] = {}
        for pac_id, cents in pol_pac_amounts.items():
            company_id = pac_to_company.get(pac_id)
            if company_id is None:
                continue
            company_node = nodes_by_id.get(company_id)
            if company_node is None or company_node.kind != "Company":
                continue
            attrs = company_node.attrs
            lat = attrs.get("latitude")
            lng = attrs.get("longitude")
            if lat is None or lng is None:
                continue
            domain = attrs.get("domain")
            slot = company_aggregate.setdefault(
                company_id,
                {
                    "company_id": company_id,
                    "name": company_node.name,
                    "domain": domain,
                    "logo_url": (
                        f"https://logo.clearbit.com/{domain}" if domain else None
                    ),
                    "hq_city": attrs.get("hq_city"),
                    "hq_state": attrs.get("hq_state"),
                    "latitude": lat,
                    "longitude": lng,
                    "total_cents": 0,
                    "pacs": [],
                },
            )
            slot["total_cents"] += cents
            pac_node = nodes_by_id.get(pac_id)
            if pac_node:
                slot["pacs"].append(
                    {
                        "id": pac_id,
                        "name": pac_node.name,
                        "amount_cents": cents,
                    }
                )

        connections = sorted(
            company_aggregate.values(),
            key=lambda c: -c["total_cents"],
        )

        # Politician's own coordinates for the map's center / starting point.
        pol_attrs = canonical.attrs
        return {
            "politician": {
                "id": canonical.id,
                "name": canonical.name,
                "party": pol_attrs.get("party"),
                "state": pol_attrs.get("state"),
                "chamber": pol_attrs.get("chamber"),
                "district": pol_attrs.get("district"),
                "latitude": pol_attrs.get("latitude"),
                "longitude": pol_attrs.get("longitude"),
            },
            "connections": connections,
        }

    def _state_members(db: GraphDB, state: str | None = None) -> list[dict]:
        """Politicians with a state, each with their tracked-PAC donation total."""
        sql = """
            SELECT n.id, n.name,
                   json_extract(n.payload, '$.state')    AS state,
                   json_extract(n.payload, '$.party')    AS party,
                   json_extract(n.payload, '$.chamber')  AS chamber,
                   json_extract(n.payload, '$.district') AS district,
                   COALESCE(d.total_cents, 0)            AS total_cents
            FROM nodes n
            LEFT JOIN (
                SELECT dst_id,
                       SUM(json_extract(payload, '$.amount_cents')) AS total_cents
                FROM edges WHERE kind = 'Donation' GROUP BY dst_id
            ) d ON d.dst_id = n.id
            WHERE n.kind = 'Politician'
              AND json_extract(n.payload, '$.state') IS NOT NULL
              AND COALESCE(json_extract(n.payload, '$.level'), 'federal') = 'federal'
        """
        params: list[Any] = []
        if state is not None:
            sql += " AND json_extract(n.payload, '$.state') = ?"
            params.append(state)
        return [dict(r) for r in db.conn.execute(sql, params).fetchall()]

    def _donation_period(db: GraphDB) -> dict:
        row = db.conn.execute(
            "SELECT MIN(as_of_date) AS first, MAX(as_of_date) AS last "
            "FROM edges WHERE kind = 'Donation'"
        ).fetchone()
        return {"first": row["first"], "last": row["last"]}

    def _officials(db: GraphDB, state: str | None = None, office: str | None = None) -> list[dict]:
        """State and local officials, with whether their listed term covers today."""
        sql = """
            SELECT id, name,
                   json_extract(payload, '$.state')        AS state,
                   json_extract(payload, '$.party')        AS party,
                   json_extract(payload, '$.level')        AS level,
                   json_extract(payload, '$.office')       AS office,
                   json_extract(payload, '$.jurisdiction') AS jurisdiction,
                   json_extract(payload, '$.district')     AS district,
                   json_extract(payload, '$.term_start')   AS term_start,
                   json_extract(payload, '$.term_end')     AS term_end
            FROM nodes
            WHERE kind = 'Politician'
              AND json_extract(payload, '$.level') IN ('state', 'local')
        """
        params: list[Any] = []
        if state is not None:
            sql += " AND json_extract(payload, '$.state') = ?"
            params.append(state)
        if office is not None:
            sql += " AND json_extract(payload, '$.office') = ?"
            params.append(office)
        today = date.today().isoformat()
        out = []
        for r in db.conn.execute(sql, params):
            row = dict(r)
            row["term_current"] = (row["term_start"] is None or row["term_start"] <= today) and (
                row["term_end"] is None or row["term_end"] >= today
            )
            out.append(row)
        return out

    def _pick_governor(governors: list[dict]) -> dict | None:
        """The sitting governor, else the one whose listed term ended last."""
        if not governors:
            return None
        return max(governors, key=lambda g: (g["term_current"], g["term_end"] or "9999"))

    @application.get("/map/states")
    def map_states(db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        """Per-state rollup for the state map: delegation by chamber and
        party, plus total donations received from tracked corporate PACs."""
        states: dict[str, dict] = {}
        for m in _state_members(db):
            slot = states.setdefault(
                m["state"],
                {
                    "code": m["state"],
                    "members": 0,
                    "senate": {},
                    "house": {},
                    "parties": {},
                    "total_cents": 0,
                },
            )
            party = m["party"] or "UNK"
            slot["members"] += 1
            slot["parties"][party] = slot["parties"].get(party, 0) + 1
            if m["chamber"] in ("senate", "house"):
                chamber = slot[m["chamber"]]
                chamber[party] = chamber.get(party, 0) + 1
            slot["total_cents"] += int(m["total_cents"])
        governors: dict[str, list[dict]] = {}
        for g in _officials(db, office="governor"):
            governors.setdefault(g["state"], []).append(g)
        for code, slot in states.items():
            slot["governor"] = _pick_governor(governors.get(code, []))
        return {
            "states": sorted(states.values(), key=lambda s: s["code"]),
            "donation_period": _donation_period(db),
        }

    @application.get("/states/{code}/officials")
    def state_officials(code: str, db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        """A state's governor, other statewide officers, the party split of
        its legislature, and its mayors."""
        code = code.upper()
        people = _officials(db, code)
        by_office: dict[str, list[dict]] = {}
        for person in people:
            by_office.setdefault(person["office"], []).append(person)

        def party_counts(office: str) -> dict[str, int]:
            counts: dict[str, int] = {}
            for person in by_office.get(office, []):
                if person["term_current"]:
                    party = person["party"] or "UNK"
                    counts[party] = counts.get(party, 0) + 1
            return counts

        executive_order = [
            "lt_governor", "attorney_general", "secretary_of_state",
            "chief_election_officer", "treasurer", "auditor",
        ]
        executives = [
            person
            for office in executive_order
            for person in sorted(by_office.get(office, []), key=lambda x: x["name"])
            if person["term_current"]
        ]
        return {
            "code": code,
            "governor": _pick_governor(by_office.get("governor", [])),
            "executives": executives,
            "legislature": {
                office: party_counts(office)
                for office in ("state_upper", "state_lower", "state_legislature")
                if by_office.get(office)
            },
            "mayors": sorted(
                by_office.get("mayor", []),
                key=lambda m: (not m["term_current"], m["jurisdiction"] or "", m["name"]),
            ),
        }

    @application.get("/states/{code}")
    def read_state(code: str, db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        """One state's delegation, with each member's tracked-PAC total and
        the companies whose PACs gave the most to the delegation."""
        code = code.upper()
        members = _state_members(db, code)
        if not members:
            raise HTTPException(status_code=404, detail=f"unknown state: {code}")

        chamber_rank = {"senate": 0, "house": 1}

        def district_num(m: dict) -> int:
            try:
                return int(m["district"])
            except (TypeError, ValueError):
                return 0

        members.sort(
            key=lambda m: (chamber_rank.get(m["chamber"], 2), district_num(m), m["name"])
        )

        # Donation -> PAC -> parent Company, restricted to this delegation.
        company_rows = db.conn.execute(
            """
            SELECT c.id AS company_id, c.name AS name,
                   SUM(json_extract(d.payload, '$.amount_cents')) AS total_cents,
                   COUNT(DISTINCT d.dst_id) AS recipients
            FROM edges d
            JOIN nodes pol ON pol.id = d.dst_id
            JOIN edges bp ON bp.kind = 'BusinessPartnership' AND bp.dst_id = d.src_id
            JOIN nodes c ON c.id = bp.src_id AND c.kind = 'Company'
            WHERE d.kind = 'Donation'
              AND pol.kind = 'Politician'
              AND COALESCE(json_extract(pol.payload, '$.level'), 'federal') = 'federal'
              AND json_extract(pol.payload, '$.state') = ?
            GROUP BY c.id, c.name
            ORDER BY total_cents DESC, c.name
            """,
            (code,),
        ).fetchall()

        return {
            "code": code,
            "members": members,
            "total_cents": sum(int(m["total_cents"]) for m in members),
            "companies": [dict(r) for r in company_rows],
            "donation_period": _donation_period(db),
        }

    roll_call_cols = (
        "id, chamber, congress, session, number, voted_at, question, result, "
        "category, measure, title, yeas, nays, present, not_voting, source_url"
    )
    vote_positions = ("yea", "nay", "present", "not_voting", "other")

    def _has_votes(db: GraphDB) -> bool:
        """False for databases created before the vote tables existed."""
        return (
            db.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'roll_calls'"
            ).fetchone()
            is not None
        )

    def _roll_call_filters(
        chamber: str | None, category: str | None, measure: str | None
    ) -> tuple[str, list[Any]]:
        clauses, params = ["1 = 1"], []
        if chamber:
            clauses.append("chamber = ?")
            params.append(chamber)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if measure:
            clauses.append("measure = ?")
            params.append(measure)
        return " AND ".join(clauses), params

    @application.get("/votes")
    def list_votes(
        db: Annotated[GraphDB, Depends(get_db)],
        chamber: Annotated[str | None, Query(pattern="^(house|senate)$")] = None,
        category: Annotated[
            str | None, Query(pattern="^(legislation|nomination|procedural)$")
        ] = None,
        measure: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """Roll-call votes, newest first."""
        if not _has_votes(db):
            return {"votes": [], "total": 0, "limit": limit, "offset": offset}
        where, params = _roll_call_filters(chamber, category, measure)
        total = db.conn.execute(
            f"SELECT COUNT(*) FROM roll_calls WHERE {where}", params
        ).fetchone()[0]
        rows = db.conn.execute(
            f"SELECT {roll_call_cols} FROM roll_calls WHERE {where} "
            "ORDER BY voted_at DESC, number DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        return {
            "votes": bills.describe(db, [dict(r) for r in rows]),
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @application.get("/votes/{roll_call_id}")
    def read_vote(roll_call_id: str, db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        """One roll call: every member's position, plus party and state tallies."""
        row = (
            db.conn.execute(
                f"SELECT {roll_call_cols} FROM roll_calls WHERE id = ?", (roll_call_id,)
            ).fetchone()
            if _has_votes(db)
            else None
        )
        if row is None:
            raise HTTPException(status_code=404, detail=f"unknown vote: {roll_call_id}")
        members = [
            dict(r)
            for r in db.conn.execute(
                """
                SELECT mv.politician_id AS id, n.name AS name, mv.position AS position,
                       json_extract(n.payload, '$.party') AS party,
                       json_extract(n.payload, '$.state') AS state
                FROM member_votes mv
                LEFT JOIN nodes n ON n.id = mv.politician_id
                WHERE mv.roll_call_id = ?
                ORDER BY n.name IS NULL, n.name
                """,
                (roll_call_id,),
            )
        ]

        def tally(key: str) -> list[dict]:
            groups: dict[str, dict] = {}
            for m in members:
                if m[key] is None:
                    continue
                slot = groups.setdefault(m[key], {key: m[key], **dict.fromkeys(vote_positions, 0)})
                slot[m["position"]] += 1
            return sorted(groups.values(), key=lambda g: g[key])

        return {
            "vote": dict(row),
            "bill": bills.get(db, row["congress"], row["measure"]),
            "members": members,
            "by_party": tally("party"),
            "by_state": tally("state"),
        }

    @application.get("/bills")
    def list_bills(
        db: Annotated[GraphDB, Depends(get_db)],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """Bills and resolutions that have had a roll-call vote, most recently
        voted first, each with its latest vote. Measures that never reached a
        recorded vote are not in this dataset."""
        if not _has_votes(db):
            return {"bills": [], "total": 0, "limit": limit, "offset": offset}
        total = db.conn.execute(
            "SELECT COUNT(*) FROM (SELECT 1 FROM roll_calls "
            "WHERE category = 'legislation' GROUP BY congress, measure)"
        ).fetchone()[0]
        rows = db.conn.execute(
            """
            WITH ranked AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY congress, measure
                           ORDER BY voted_at DESC, chamber, number DESC
                       ) AS recency,
                       COUNT(*) OVER (PARTITION BY congress, measure) AS roll_calls,
                       FIRST_VALUE(title) OVER (
                           PARTITION BY congress, measure
                           ORDER BY (question LIKE '%Passage%' OR question LIKE '%Pass%') DESC,
                                    (question LIKE '%Amendment%') ASC,
                                    voted_at, number
                       ) AS bill_title
                FROM roll_calls
                WHERE category = 'legislation'
            )
            SELECT congress, measure, bill_title AS title, roll_calls,
                   id AS last_vote_id, chamber AS last_chamber, voted_at AS last_voted_at,
                   question AS last_question, result AS last_result,
                   yeas AS last_yeas, nays AS last_nays
            FROM ranked WHERE recency = 1
            ORDER BY last_voted_at DESC, measure
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        return {
            "bills": bills.describe(db, [dict(r) for r in rows]),
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @application.get("/politicians/{node_id}/votes")
    def politician_votes(
        node_id: str,
        db: Annotated[GraphDB, Depends(get_db)],
        category: Annotated[
            str | None, Query(pattern="^(legislation|nomination|procedural)$")
        ] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 25,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """How one member voted, newest first, with a count per position."""
        canonical = get_node(db, node_id)
        if canonical is None:
            raise HTTPException(status_code=404, detail=f"unknown node: {node_id}")
        if not _has_votes(db):
            return {"votes": [], "positions": {}, "limit": limit, "offset": offset}
        where, params = _roll_call_filters(None, category, None)
        positions = {
            r["position"]: r["n"]
            for r in db.conn.execute(
                f"""
                SELECT mv.position AS position, COUNT(*) AS n
                FROM member_votes mv JOIN roll_calls rc ON rc.id = mv.roll_call_id
                WHERE mv.politician_id = ? AND {where} GROUP BY mv.position
                """,
                (canonical.id, *params),
            )
        }
        rows = db.conn.execute(
            f"""
            SELECT mv.position AS position, {roll_call_cols}
            FROM member_votes mv JOIN roll_calls rc ON rc.id = mv.roll_call_id
            WHERE mv.politician_id = ? AND {where}
            ORDER BY voted_at DESC, number DESC LIMIT ? OFFSET ?
            """,
            (canonical.id, *params, limit, offset),
        ).fetchall()
        return {
            "votes": disclosures.near_votes(
                db, canonical.id, bills.describe(db, [dict(r) for r in rows])
            ),
            "positions": positions,
            "limit": limit,
            "offset": offset,
        }

    @application.get("/states/{code}/votes")
    def state_votes(
        code: str,
        db: Annotated[GraphDB, Depends(get_db)],
        limit: Annotated[int, Query(ge=1, le=50)] = 8,
    ) -> dict:
        """Recent votes on legislation, with how this state's delegation split."""
        code = code.upper()
        ids = [m["id"] for m in _state_members(db, code)]
        if not ids:
            raise HTTPException(status_code=404, detail=f"unknown state: {code}")
        if not _has_votes(db):
            return {"code": code, "votes": []}
        marks = ",".join("?" * len(ids))
        tallies = ", ".join(
            f"SUM(mv.position = '{p}') AS delegation_{p}" for p in vote_positions[:4]
        )
        rows = db.conn.execute(
            f"""
            SELECT {roll_call_cols}, {tallies}
            FROM member_votes mv JOIN roll_calls rc ON rc.id = mv.roll_call_id
            WHERE mv.politician_id IN ({marks}) AND rc.category = 'legislation'
            GROUP BY rc.id
            ORDER BY rc.voted_at DESC, rc.number DESC LIMIT ?
            """,
            (*ids, limit),
        ).fetchall()
        return {"code": code, "votes": bills.describe(db, [dict(r) for r in rows])}

    def _has_table(db: GraphDB, name: str) -> bool:
        return (
            db.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
            ).fetchone()
            is not None
        )

    @application.get("/elections/president")
    def presidential_results(db: Annotated[GraphDB, Depends(get_db)]) -> dict:
        """Presidential results for every state and election on record.

        ``margin`` is the Democratic share minus the Republican share of all
        votes cast, in percentage points: positive is a Democratic lead.
        ``shift`` is the change in margin from the previous election.
        """
        empty = {"years": [], "national": [], "states": {}, "source_url": None}
        if not _has_table(db, "state_results"):
            return empty
        rows = db.conn.execute(
            "SELECT * FROM state_results WHERE office = 'president' ORDER BY state, year"
        ).fetchall()
        if not rows:
            return empty

        def margin(dem: int, rep: int, total: int) -> float | None:
            return round((dem - rep) / total * 100, 2) if total else None

        states: dict[str, list[dict]] = {}
        national: dict[int, list[int]] = {}
        for r in rows:
            m = margin(r["dem_votes"], r["rep_votes"], r["total_votes"])
            history = states.setdefault(r["state"], [])
            previous = history[-1]["margin"] if history else None
            history.append(
                {
                    "year": r["year"],
                    "dem_votes": r["dem_votes"],
                    "rep_votes": r["rep_votes"],
                    "total_votes": r["total_votes"],
                    "dem_candidate": r["dem_candidate"],
                    "rep_candidate": r["rep_candidate"],
                    "margin": m,
                    "shift": (
                        round(m - previous, 2)
                        if m is not None and previous is not None
                        else None
                    ),
                    "winner": (
                        None if m is None or m == 0 else ("DEM" if m > 0 else "REP")
                    ),
                }
            )
            sums = national.setdefault(r["year"], [0, 0, 0])
            sums[0] += r["dem_votes"]
            sums[1] += r["rep_votes"]
            sums[2] += r["total_votes"]
        return {
            "years": sorted(national),
            "national": [
                {"year": year, "margin": margin(*national[year])} for year in sorted(national)
            ],
            "states": states,
            "source_url": rows[0]["source_url"],
        }

    @application.get("/edges-between")
    def read_edges_between(
        db: Annotated[GraphDB, Depends(get_db)],
        a: Annotated[str, Query()],
        b: Annotated[str, Query()],
        evidence_type: Annotated[list[str] | None, Query()] = None,
        directed: Annotated[bool, Query()] = False,
    ) -> dict:
        return {
            "edges": edges_between(
                db, a, b, evidence_types=evidence_type, directed=directed
            )
        }

    campaigns.register(application, get_db)
    donors.register(application, get_db)
    companies.register(application, get_db)
    news.register(application, get_db)
    disclosures.register(application, get_db)

    return application


# Module-level app for ``uvicorn pge.api:app``.
app = create_app()
