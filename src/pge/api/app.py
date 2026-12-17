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
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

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
        with GraphDB.open(db_path) as db:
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
        return {
            "states": sorted(states.values(), key=lambda s: s["code"]),
            "donation_period": _donation_period(db),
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

    return application


# Module-level app for ``uvicorn pge.api:app``.
app = create_app()
