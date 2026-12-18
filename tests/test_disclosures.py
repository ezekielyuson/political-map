"""House financial disclosures: reading reports and the profile endpoint."""

from pathlib import Path

from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode
from pge.sources.disclosures import extract, ingest, parse

FIXTURES = Path(__file__).parent / "fixtures" / "disclosures"


def test_parse_trades():
    rows = parse.trades((FIXTURES / "ptr.txt").read_text())
    first = rows[0]
    assert first["asset"] == "ACCELLERON INDS U/ADR (ACLLY)"
    assert (first["ticker"], first["asset_type"], first["owner"]) == ("ACLLY", "ST", "joint")
    assert (first["tx_type"], first["tx_date"]) == ("sale", "2026-11-10")
    assert (first["amount_min"], first["amount_max"]) == (1001, 15000)
    assert first["account"] == "Hern Family Revocable Trust"
    wrapped = rows[1]  # name and amount both run onto a second line
    assert wrapped["asset"] == "ASML Holding N.V. - New York Registry Shares (ASML)"
    assert (wrapped["tx_type"], wrapped["amount_max"]) == ("partial_sale", 50000)
    assert rows[3]["owner"] == "self"


def test_parse_holdings():
    rows = parse.holdings((FIXTURES / "annual.txt").read_text())
    by_name = {r["asset"]: r for r in rows}
    stock = by_name["Alphabet Inc. - Class A (GOOGL)"]
    assert (stock["ticker"], stock["asset_type"], stock["owner"]) == ("GOOGL", "ST", "spouse")
    assert (stock["value_min"], stock["value_max"]) == (5000001, 25000000)
    assert by_name["45 Belden Place - Four Story Commercial Building"]["asset_type"] == "RP"
    assert by_name["Aristotle LLC"]["value_max"] == 50000
    assert parse._money("Over $50,000,000") == (50000000, None)
    assert parse._asset("My IRA ⇒ Apple Inc. (AAPL) [ST]")["held_in"] == "My IRA"


def test_index_keeps_only_the_members_own_reports():
    members = extract.member_index(
        [{"id": {"bioguide": "P1"}, "name": {"last": "Pelosi"},
          "terms": [{"type": "rep", "state": "CA", "district": 11, "end": "2027-01-03"}]}]
    )
    index = (
        "Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID\r\n"
        "Hon.\tPelosi\tNancy\t\tP\tCA11\t2026\t12/11/2026\t20037991\r\n"
        "\tSmith\tJo\t\tP\tCA11\t2026\t1/2/2026\t20000001\r\n"
        "Hon.\tPelosi\tNancy\t\tX\tCA11\t2026\t5/1/2026\t30000001\r\n"
    )
    rows = extract.filings_for_members(index, members)
    assert [(r["doc_id"], r["kind"], r["filed"]) for r in rows] == [
        ("20037991", "trades", "2026-12-11")
    ]
    assert rows[0]["url"].endswith("/ptr-pdfs/2026/20037991.pdf")


def test_endpoint(tmp_path):
    seeds = tmp_path / "seeds"
    filing = {"doc_id": "1", "politician_id": "pol:P1", "kind": "trades", "year": "2026",
              "filed": "2026-12-11", "url": "https://x/1.pdf", "readable": 1, "items": 1}
    paper = {**filing, "doc_id": "2", "readable": 0, "items": 0}
    annual = {**filing, "doc_id": "3", "kind": "annual", "year": "2025", "filed": "2026-05-15"}
    extract._write(seeds / "filings.csv", extract.FILING_FIELDS, [filing, paper, annual])
    trade = parse.trades((FIXTURES / "ptr.txt").read_text())[0]
    extract._write(seeds / "trades.csv", extract.TRADE_FIELDS,
                   [{"doc_id": "1", "politician_id": "pol:P1", **trade}])
    held = [{"doc_id": "3", "politician_id": "pol:P1", "year": "2025", **h}
            for h in parse.holdings((FIXTURES / "annual.txt").read_text())[:3]]
    extract._write(seeds / "holdings.csv", extract.HOLDING_FIELDS, held)
    db_path = tmp_path / "pge.db"
    init_db(db_path)
    with GraphDB.open(db_path) as db:
        for pid, chamber in (("P1", "house"), ("S1", "senate")):
            upsert_node(db, PoliticianNode(id=f"pol:{pid}", name=pid, bioguide_id=pid,
                                           state="CA", chamber=chamber, party="DEM"))
        assert ingest.ingest(db, seeds) == {"filings": 3, "trades": 1, "holdings": 3}
    client = TestClient(create_app(db_path))
    body = client.get("/politicians/pol:P1/disclosures").json()
    assert body["coverage"] and body["trades_total"] == 1 and body["holdings_total"] == 3
    assert body["annual"]["doc_id"] == "3"
    assert body["holdings_range"] == {"min": 15000003, "max": 75000000, "open_ended": False}
    assert body["trades"][0]["url"] == "https://x/1.pdf"
    assert [f["doc_id"] for f in body["unreadable"]] == ["2"]
    assert client.get("/politicians/pol:S1/disclosures").json()["trades_total"] == 0
    # Trades beside votes: the fixture trade is dated 2026-11-10.
    with GraphDB.open(db_path) as db:
        from pge.api.disclosures import near_votes

        votes = near_votes(db, "pol:P1", [{"voted_at": "2026-11-17"}, {"voted_at": "2026-06-01"}])
    assert votes[0]["nearby_trades"]["total"] == 1
    assert votes[0]["nearby_trades"]["trades"][0]["days_from_vote"] == -7
    assert votes[1]["nearby_trades"]["total"] == 0
    overview = client.get("/trades").json()
    assert overview["totals"]["trades"] == 1 and overview["most_active"][0]["id"] == "pol:P1"
    assert overview["largest"][0]["holdings"] == 3
    assert client.get("/votes/none/trades").json()["total"] == 0


SENATE_PTR = """<table><thead><tr><th>#</th><th>Transaction Date</th><th>Owner</th><th>Ticker</th>
<th>Asset Name</th><th>Asset Type</th><th>Type</th><th>Amount</th><th>Comment</th></tr></thead>
<tr><td>1</td><td>11/30/2026</td><td>Spouse</td><td>--</td>
<td><strong>AAPL - Apple Inc. - Common Stock</strong></td><td>Stock</td><td>Sale (Partial)</td>
<td>$50,001 - $100,000</td><td>--</td></tr></table>"""
SENATE_ANNUAL = """<table><tr><th></th><th>Asset</th><th>Asset Type</th><th>Owner</th><th>Value</th>
<th>Income Type</th><th>Income</th></tr>
<tr><td>1</td><td><strong>Family IRA</strong><div class="muted"></div></td>
<td>Retirement Plans<div class="muted">IRA</div></td><td>Self</td><td>--</td><td></td><td></td></tr>
<tr><td>1.1</td><td><strong><a href="#">CAT</a> - Caterpillar, Inc.</strong></td>
<td>Corporate Securities<div class="muted">Stock</div></td><td>Joint</td>
<td>Over $50,000,000</td><td>Dividends</td><td>$1</td></tr></table>"""


def test_senate_pages():
    from pge.sources.disclosures import senate

    (trade,) = senate.trades(SENATE_PTR)
    assert (trade["ticker"], trade["asset"]) == ("AAPL", "Apple Inc. - Common Stock")
    assert (trade["owner"], trade["tx_type"], trade["tx_date"]) == ("spouse", "partial_sale", "2026-11-30")
    assert (trade["amount_min"], trade["amount_max"]) == (50001, 100000)
    (held,) = senate.holdings(SENATE_ANNUAL)  # the account row itself is skipped
    assert (held["asset"], held["ticker"], held["held_in"]) == ("Caterpillar, Inc.", "CAT", "Family IRA")
    assert (held["asset_type"], held["owner"], held["value_min"], held["value_max"]) == (
        "Stock", "joint", 50000000, "")
    senators = senate.senator_index(
        [{"id": {"bioguide": b}, "name": {"first": f, "last": "Scott"}, "terms": [{"type": "sen"}]}
         for b, f in (("R", "Rick"), ("T", "Tim"))]
        + [{"id": {"bioguide": "L"}, "name": {"first": "Ben", "last": "Luján"},
            "terms": [{"type": "sen"}]}]
    )
    assert senate.match(senators, "Tim", "Scott") == "pol:T"
    assert senate.match(senators, "Ben Ray", "Lujan") == "pol:L"
    rows = [
        ["Tim", "Scott", "", '<a href="/search/view/annual/aa-1/">Annual Report for CY 2025</a>', "05/15/2026"],
        ["Tim", "Scott", "", '<a href="/search/view/annual/bb-2/">Annual Report for CY 2025 (Amendment 1)</a>', "10/06/2026"],
    ]
    (kept,) = senate.listed_filings(rows, "annual", senators)
    assert (kept["doc_id"], kept["year"], kept["filed"]) == ("bb-2", "2025", "2026-10-06")
