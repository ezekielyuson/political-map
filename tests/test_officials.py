"""State and local officials from the Open States people dataset."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode
from pge.sources.openstates.ingest import ingest_officials, pick_role

TODAY = date.today()
FUTURE = (TODAY + timedelta(days=400)).isoformat()
RECENT = (TODAY - timedelta(days=10)).isoformat()
LONG_AGO = (TODAY - timedelta(days=900)).isoformat()


def _person(root: Path, state: str, folder: str, slug: str, **record: object) -> None:
    path = root / "data" / state / folder / f"{slug}.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    record.setdefault("id", f"ocd-person/{slug}")
    path.write_text(yaml.safe_dump(record))


@pytest.fixture
def people(tmp_path: Path) -> Path:
    root = tmp_path / "people"
    gov = "ocd-jurisdiction/country:us/state:nv/government"
    _person(root, "nv", "executive", "gov-now", name="Gov Now",
            party=[{"name": "Republican"}],
            roles=[{"type": "governor", "start_date": "2023-01-02",
                    "end_date": FUTURE, "jurisdiction": gov}])
    _person(root, "nv", "executive", "gov-old", name="Gov Old",
            party=[{"name": "Democratic"}],
            roles=[{"type": "governor", "end_date": LONG_AGO, "jurisdiction": gov}])
    _person(root, "nv", "executive", "ag", name="Attorney G",
            party=[{"name": "Democratic"}],
            roles=[{"type": "attorney general", "end_date": FUTURE, "jurisdiction": gov}])
    _person(root, "nv", "legislature", "sen-1", name="State Sen",
            party=[{"name": "Democratic/Working Families"}],
            roles=[{"type": "upper", "district": 4, "jurisdiction": gov}])
    _person(root, "nv", "municipalities", "mayor-1", name="Mayor One",
            roles=[{"type": "mayor", "end_date": LONG_AGO,
                    "jurisdiction": "ocd-jurisdiction/country:us/state:nv/place:reno/government"}])
    _person(root, "hi", "executive", "gov-lapsed", name="Gov Lapsed",
            party=[{"name": "Democratic"}],
            roles=[{"type": "governor", "end_date": RECENT, "jurisdiction": "x"}])
    # Congress lives under ``us`` and must be ignored.
    _person(root, "us", "legislature", "rep", name="Fed Rep",
            roles=[{"type": "lower", "jurisdiction": "x"}])
    (root / "data" / "nv" / "municipalities.yml").write_text(yaml.safe_dump([
        {"name": "Reno",
         "id": "ocd-jurisdiction/country:us/state:nv/place:reno/government"},
    ]))
    return root


@pytest.fixture
def officials_client(tmp_path: Path, people: Path) -> TestClient:
    path = tmp_path / "pge.db"
    init_db(path)
    with GraphDB.open(path) as db:
        upsert_node(db, PoliticianNode(
            id="pol:N1", name="Fed Senator", state="NV", chamber="senate", party="DEM",
        ))
        ingest_officials(db, people)
    return TestClient(create_app(path))


def test_pick_role_prefers_the_one_in_force() -> None:
    roles = [
        {"type": "lower", "start_date": "2015-01-01", "end_date": "2019-01-01"},
        {"type": "upper", "start_date": "2019-01-01"},
        {"type": "unknown-office"},
    ]
    assert pick_role(roles, TODAY)["type"] == "upper"
    assert pick_role([{"type": "unknown-office"}], TODAY) is None


def test_ingest_counts_and_removes_people_no_longer_listed(
    tmp_path: Path, people: Path
) -> None:
    path = tmp_path / "pge.db"
    init_db(path)
    with GraphDB.open(path) as db:
        counts = ingest_officials(db, people)
        # Gov Old's term ended years ago: a leftover file, skipped.
        assert counts == {
            "governor": 2, "attorney_general": 1, "state_upper": 1, "mayor": 1,
            "removed": 0,
        }
        (people / "data" / "nv" / "executive" / "ag.yml").unlink()
        assert ingest_officials(db, people)["removed"] == 1
        ids = {r[0] for r in db.conn.execute("SELECT id FROM nodes")}
    assert "pol:os:ag" not in ids
    assert "pol:os:rep" not in ids


def test_state_officials(officials_client: TestClient) -> None:
    body = officials_client.get("/states/nv/officials").json()
    assert body["governor"]["name"] == "Gov Now"
    assert body["governor"]["party"] == "REP"
    assert body["governor"]["term_current"] is True
    assert [e["office"] for e in body["executives"]] == ["attorney_general"]
    # Fusion ticket folds into the major party.
    assert body["legislature"] == {"state_upper": {"DEM": 1}}
    mayor = body["mayors"][0]
    assert (mayor["jurisdiction"], mayor["party"], mayor["term_current"]) == (
        "Reno", None, False,
    )


def test_lapsed_governor_is_reported_as_not_current(officials_client: TestClient) -> None:
    gov = officials_client.get("/states/HI/officials").json()["governor"]
    assert gov["name"] == "Gov Lapsed"
    assert gov["term_current"] is False


def test_state_rollups_count_only_congress(officials_client: TestClient) -> None:
    states = {s["code"]: s for s in officials_client.get("/map/states").json()["states"]}
    # Only the federal senator; no state legislators, mayors or governors.
    assert set(states) == {"NV"}
    assert states["NV"]["members"] == 1
    assert states["NV"]["governor"]["name"] == "Gov Now"
    members = officials_client.get("/states/NV").json()["members"]
    assert [m["id"] for m in members] == ["pol:N1"]
