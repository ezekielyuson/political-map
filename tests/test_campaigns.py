"""Campaign finance: parsing the FEC files and the endpoints built on them."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.sources.campaigns.ingest import (
    Campaign,
    OutsideSpender,
    display_name,
    merge_shared_committees,
    parse_expenditures,
    parse_summaries,
    write,
)

FIXTURES = Path(__file__).parent / "fixtures" / "campaigns"


def test_display_name():
    assert display_name("CARL, JERRY LEE, JR") == "Jerry Lee Carl Jr."
    assert display_name("SMITH-JONES, ANN MS.") == "Ann Smith-Jones"
    assert display_name("DOE, JOHN III") == "John Doe III"
    assert display_name("MCCORMICK, DAVE") == "Dave McCormick"
    assert display_name("VINDMAN, YEVGENY 'EUGENE'") == "Yevgeny 'Eugene' Vindman"


def test_parse_summaries_keeps_house_and_senate_with_money():
    campaigns = {c.cand_id: c for c in parse_summaries(FIXTURES / "candidate_summary.csv", 2024)}
    # The presidential row and the candidate with no money are left out.
    assert set(campaigns) == {"H0AZ01001", "H0AZ01002", "S0AZ00003"}

    doe = campaigns["H0AZ01001"]
    assert (doe.name, doe.status, doe.district) == ("Jane Q Doe Jr.", "incumbent", "01")
    assert (doe.receipts, doe.cash_on_hand) == (100050, 10050)
    assert (doe.small_individual, doe.large_individual, doe.pac) == (30000, 40000, 20000)
    assert doe.coverage_end == "2024-12-31"

    # Own contributions and loans both count as self-funding.
    assert campaigns["H0AZ01002"].self_funded == 300000
    senate = campaigns["S0AZ00003"]
    assert (senate.party, senate.district, senate.status) == ("DEM", None, "open")


def test_parse_expenditures_counts_each_transaction_once():
    spenders = {
        (s.cand_id, s.spender_id): s
        for s in parse_expenditures(FIXTURES / "independent_expenditure.csv", 2024)
    }
    # T1 was amended from $100 to $150: only the amendment counts.
    assert spenders[("H0AZ01001", "C001")].support == 15000
    assert spenders[("H0AZ01001", "C002")].oppose == 9525
    assert ("", "C003") not in spenders


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "pge.db"
    init_db(path)
    with GraphDB.open(path) as db:
        result = write(
            db,
            2024,
            parse_summaries(FIXTURES / "candidate_summary.csv", 2024),
            parse_expenditures(FIXTURES / "independent_expenditure.csv", 2024),
            {},
        )
    # Spending aimed at candidates without a campaign on file is dropped.
    assert result == {"campaigns": 3, "linked_to_members": 0, "outside_spenders": 2}
    return TestClient(create_app(path))


def test_list_campaigns(client):
    body = client.get("/campaigns").json()
    assert body["cycle"] == 2024 and body["total"] == 3
    assert [c["cand_id"] for c in body["campaigns"]] == ["H0AZ01002", "H0AZ01001", "S0AZ00003"]
    doe = body["campaigns"][1]
    assert (doe["outside_support"], doe["outside_oppose"]) == (15000, 9525)
    # 1000.50 raised, 950 of it from the named sources.
    assert doe["other"] == 5050

    senate = client.get("/campaigns", params={"office": "S"}).json()
    assert [c["cand_id"] for c in senate["campaigns"]] == ["S0AZ00003"]
    assert client.get("/campaigns", params={"sort": "nope"}).status_code == 400


def test_overview_and_detail(client):
    overview = client.get("/campaigns/overview").json()
    assert overview["totals"]["candidates"] == 3
    assert overview["totals"]["outside_oppose"] == 9525
    top = overview["contests"][0]
    assert (top["state"], top["office"], top["district"], top["candidates"]) == ("AZ", "H", "01", 2)
    assert overview["spenders"][0]["spender_name"] == "Friends PAC"

    detail = client.get("/campaigns/H0AZ01001").json()
    cycle = detail["cycles"][0]
    assert [s["spender_id"] for s in cycle["spenders"]] == ["C001", "C002"]
    assert [o["cand_id"] for o in cycle["opponents"]] == ["H0AZ01002"]
    assert client.get("/campaigns/NOPE").status_code == 404


def test_state_and_politician_campaigns(client):
    state = client.get("/states/az/campaigns").json()
    assert state["total"] == 3 and state["receipts"] == 630050
    assert client.get("/politicians/pol:X000000/campaigns").json() == {"campaigns": []}


def test_duplicate_candidate_ids_fold_into_one():
    def campaign(cand_id: str, receipts: int) -> Campaign:
        return Campaign(
            cand_id, 2024, "Pat Twice", "S", "WI", None, "REP", "challenger",
            receipts, 900, 100, 0, 0, 0, 0, 0, 0, None,
        )

    campaigns = [
        campaign("S1", 5_000_000),
        campaign("S2", 5_000_000),
        campaign("S3", 7_000_000),
        # Too small to be sure these are the same campaign.
        campaign("S4", 500),
        campaign("S5", 500),
    ]
    spenders = [
        OutsideSpender("S1", 2024, "C1", "A PAC", 10, 0),
        OutsideSpender("S2", 2024, "C1", "A PAC", 30, 5),
        OutsideSpender("S2", 2024, "C2", "B PAC", 0, 50),
    ]
    kept, merged = merge_shared_committees(campaigns, spenders, {})
    # S2 has more outside spending against it, so it is the id that stays.
    assert sorted(c.cand_id for c in kept) == ["S2", "S3", "S4", "S5"]
    totals = {(s.cand_id, s.spender_id): (s.support, s.oppose) for s in merged}
    assert totals == {("S2", "C1"): (40, 5), ("S2", "C2"): (0, 50)}
