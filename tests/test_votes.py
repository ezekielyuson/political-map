"""Roll-call vote parsing, storage and API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode
from pge.sources.votes.ingest import congress_session, write_roll_call
from pge.sources.votes.parse import (
    house_measure,
    is_house_roll_call,
    parse_house,
    parse_senate,
)

FIXTURES = Path(__file__).parent / "fixtures" / "votes"
HOUSE_XML = (FIXTURES / "house_roll100.xml").read_bytes()
SENATE_XML = (FIXTURES / "senate_vote100.xml").read_bytes()


def test_house_measure_citation_forms() -> None:
    assert house_measure("H R 1") == "H.R. 1"
    assert house_measure("H CON RES 14") == "H.Con.Res. 14"
    assert house_measure("S J RES 7") == "S.J.Res. 7"
    assert house_measure("S 5") == "S. 5"
    assert house_measure("QUORUM") is None
    assert house_measure("JOURNAL") is None


def test_congress_session_from_year() -> None:
    assert congress_session(2025) == (119, 1)
    assert congress_session(2026) == (119, 2)


def test_missing_house_roll_is_detected() -> None:
    assert is_house_roll_call(HOUSE_XML)
    assert not is_house_roll_call(b"<!DOCTYPE html><html>Not found</html>")


def test_parse_house_roll_call() -> None:
    rc = parse_house(HOUSE_XML)
    assert rc.id == "h119-1-100"
    assert rc.voted_at == "2025-04-10"
    assert rc.measure == "H.Con.Res. 14"
    assert rc.category == "legislation"
    assert rc.result == "Passed"
    assert (rc.yeas, rc.nays) == (216, 214)
    assert len(rc.votes) == 433
    assert ("A000370", "nay") in rc.votes
    assert ("A000055", "yea") in rc.votes


def test_parse_senate_roll_call() -> None:
    rc = parse_senate(SENATE_XML)
    assert rc.id == "s119-1-100"
    assert rc.voted_at == "2025-03-03"
    assert rc.measure == "S. 9"
    assert rc.category == "legislation"
    assert (rc.yeas, rc.nays, rc.not_voting) == (51, 45, 4)
    assert len(rc.votes) == 100
    assert ("S428", "nay") in rc.votes


@pytest.fixture
def votes_client(tmp_path: Path) -> TestClient:
    path = tmp_path / "pge.db"
    init_db(path)
    with GraphDB.open(path) as db:
        upsert_node(db, PoliticianNode(
            id="pol:A000370", name="Alma Adams", state="NC", chamber="house", party="DEM",
        ))
        upsert_node(db, PoliticianNode(
            id="pol:A000055", name="Robert Aderholt", state="AL", chamber="house", party="REP",
        ))
        upsert_node(db, PoliticianNode(
            id="pol:A000382", name="Angela Alsobrooks", state="MD", chamber="senate",
            party="DEM",
        ))
        write_roll_call(db, parse_house(HOUSE_XML), "https://example.test/h", lambda k: k)
        write_roll_call(
            db, parse_senate(SENATE_XML), "https://example.test/s",
            {"S428": "A000382"}.get,
        )
    return TestClient(create_app(path))


def test_write_roll_call_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "pge.db"
    init_db(path)
    rc = parse_house(HOUSE_XML)
    with GraphDB.open(path) as db:
        assert write_roll_call(db, rc, "u", lambda k: k) == 433
        assert write_roll_call(db, rc, "u", lambda k: k) == 433
        assert db.conn.execute("SELECT COUNT(*) FROM member_votes").fetchone()[0] == 433
        assert db.conn.execute("SELECT COUNT(*) FROM roll_calls").fetchone()[0] == 1


def test_list_votes_newest_first_with_filters(votes_client: TestClient) -> None:
    body = votes_client.get("/votes").json()
    assert body["total"] == 2
    assert [v["id"] for v in body["votes"]] == ["h119-1-100", "s119-1-100"]
    senate = votes_client.get("/votes?chamber=senate").json()
    assert [v["id"] for v in senate["votes"]] == ["s119-1-100"]
    assert votes_client.get("/votes?category=nomination").json()["total"] == 0
    assert votes_client.get("/votes?chamber=lords").status_code == 422


def test_read_vote_tallies_by_party_and_state(votes_client: TestClient) -> None:
    body = votes_client.get("/votes/h119-1-100").json()
    assert body["vote"]["measure"] == "H.Con.Res. 14"
    assert len(body["members"]) == 433
    # Only members with a node carry a party and state.
    assert body["by_party"] == [
        {"party": "DEM", "yea": 0, "nay": 1, "present": 0, "not_voting": 0, "other": 0},
        {"party": "REP", "yea": 1, "nay": 0, "present": 0, "not_voting": 0, "other": 0},
    ]
    assert [s["state"] for s in body["by_state"]] == ["AL", "NC"]
    assert votes_client.get("/votes/h999-1-1").status_code == 404


def test_bills_lists_each_measure_with_latest_vote(votes_client: TestClient) -> None:
    body = votes_client.get("/bills").json()
    assert body["total"] == 2
    first = body["bills"][0]
    assert first["measure"] == "H.Con.Res. 14"
    assert first["last_vote_id"] == "h119-1-100"
    assert first["last_result"] == "Passed"
    assert first["roll_calls"] == 1


def test_politician_votes(votes_client: TestClient) -> None:
    body = votes_client.get("/politicians/pol:A000370/votes").json()
    assert body["positions"] == {"nay": 1}
    assert body["votes"][0]["id"] == "h119-1-100"
    assert body["votes"][0]["position"] == "nay"
    assert votes_client.get("/politicians/pol:nope/votes").status_code == 404


def test_state_votes_show_delegation_split(votes_client: TestClient) -> None:
    body = votes_client.get("/states/md/votes").json()
    assert body["code"] == "MD"
    assert len(body["votes"]) == 1
    vote = body["votes"][0]
    assert vote["id"] == "s119-1-100"
    assert (vote["delegation_yea"], vote["delegation_nay"]) == (0, 1)
    assert votes_client.get("/states/ZZ/votes").status_code == 404
