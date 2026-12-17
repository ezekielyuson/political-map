"""Big donors: building the extract from FEC rows, loading it, and the API."""

import zipfile

import pytest
from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.sources.donors import extract
from pge.sources.donors.ingest import donor_id, ingest_cycle


def gift(cmte, name, amount, *, kind="15", entity="IND", memo="", employer="ACME"):
    row = [""] * 21
    row[0], row[5], row[6], row[7] = cmte, kind, entity, name
    row[8], row[9], row[11], row[12] = "AUSTIN", "TX", employer, "FOUNDER"
    row[14], row[18] = str(amount), memo
    return ("|".join(row) + "\n").encode()


def transfer(filer, kind, amount, target, pgi="G2024"):
    row = [""] * 21
    row[0], row[3], row[5], row[14], row[15] = filer, pgi, kind, str(amount), target
    return "|".join(row) + "\n"


def zipped(path, name, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(name, text)
    return path


def test_donor_key_ignores_middle_names_and_titles():
    assert extract.donor_key("MUSK, ELON REEVE MR.") == "MUSK|ELON"
    assert extract.donor_key("MUSK, ELON") == "MUSK|ELON"
    assert extract.donor_key("ADELSON, DR. MIRIAM") == "ADELSON|MIRIAM"
    assert donor_id("O'NEIL|MARY ANN") == "o-neil-mary-ann"


def test_large_gifts_filters():
    lines = [
        gift("C1", "BIG, ANN", 500000),
        gift("C1", "BIG, ANN", 9999),  # under the floor
        gift("C1", "BIG, ANN", 500000, memo="X"),  # memo: already counted elsewhere
        gift("C1", "BIG, ANN", 500000, kind="24T"),  # passed on through a conduit
        gift("C1", "SOME PAC", 500000, entity="PAC"),
        gift("C1", "BIG, ANN", -20000, kind="22Y"),
        b"garbage\n",
    ]
    rows = list(extract.large_gifts(iter(lines)))
    assert [int(r[14]) for r in rows] == [500000, -20000]


def test_committee_leans_follow_the_money(tmp_path):
    cm = {
        "CDEM": {"name": "DEM PARTY", "kind": "party", "party": "DEM"},
        "CSUPER": {"name": "SUPER", "kind": "super_pac", "party": ""},
        "CFEEDER": {"name": "FEEDER", "kind": "pac", "party": ""},
        "CSPLIT": {"name": "SPLIT", "kind": "pac", "party": ""},
        "CPRIMARY": {"name": "PRIMARY", "kind": "super_pac", "party": ""},
    }
    cand = {"H1": "REP", "H2": "DEM"}
    oth = zipped(
        tmp_path / "oth.zip",
        "itoth.txt",
        "".join(
            [
                transfer("CSUPER", "24E", 50000, "H1"),  # ads for a Republican
                transfer("CSUPER", "24A", 50000, "H2"),  # ads against a Democrat
                transfer("CFEEDER", "24G", 40000, "CSUPER"),  # funds the super PAC
                transfer("CSPLIT", "24K", 20000, "H1"),
                transfer("CSPLIT", "24K", 20000, "H2"),
                # Attacking a Republican in a primary says nothing about side.
                transfer("CPRIMARY", "24A", 90000, "H1", pgi="P2024"),
            ]
        ),
    )
    leans = extract.committee_leans(oth, cm, cand)
    assert leans["CDEM"] == "DEM"
    assert leans["CSUPER"] == "REP"
    assert leans["CFEEDER"] == "REP"  # learned on the second pass
    assert "CSPLIT" not in leans
    assert "CPRIMARY" not in leans


def test_build_totals_refunds_and_threshold():
    cm = {
        "C1": {"name": "SUPER", "kind": "super_pac", "party": ""},
        "C2": {"name": "DEM PARTY", "kind": "party", "party": "DEM"},
    }
    lines = [
        gift("C1", "BIG, ANN Q", 900000),
        gift("C1", "BIG, ANN", 200000, employer="OTHER"),
        gift("C1", "BIG, ANN", -50000, kind="22Y"),  # refund
        gift("C2", "BIG, ANN", 100000),
        gift("C2", "SMALL, BOB", 999999),  # just under $1 million
    ]
    rows = extract.build(extract.large_gifts(iter(lines)), cm, {"C1": "REP", "C2": "DEM"})
    assert {r["donor_key"] for r in rows} == {"BIG|ANN"}
    by_cmte = {r["cmte_id"]: r for r in rows}
    assert by_cmte["C1"]["amount"] == 1_050_000
    assert (by_cmte["C1"]["lean"], by_cmte["C1"]["lean_basis"]) == ("REP", "spending")
    assert (by_cmte["C2"]["lean"], by_cmte["C2"]["lean_basis"]) == ("DEM", "party")
    # The spelling and employer attached to the most money win.
    assert (rows[0]["name"], rows[0]["employer"]) == ("Ann Q Big", "ACME")


def test_build_joins_nicknames_and_drops_organisations():
    cm = {"C1": {"name": "SUPER", "kind": "super_pac", "party": ""}}
    lines = [
        gift("C1", "LARSEN, CHRIS", 600000),
        gift("C1", "LARSEN, CHRISTIAN", 700000),  # same city: one person
        gift("C1", "NEA ADVOCACY FUND, ASSOCIATION", 5_000_000),
        gift("C1", "NEXT NY INC", 5_000_000),
    ]
    rows = extract.build(extract.large_gifts(iter(lines)), cm, {})
    assert [(r["donor_key"], r["amount"]) for r in rows] == [("LARSEN|CHRISTIAN", 1_300_000)]


@pytest.fixture
def client(tmp_path):
    cm = {
        "C1": {"name": "SUPER", "kind": "super_pac", "party": ""},
        "C2": {"name": "DEM PARTY", "kind": "party", "party": "DEM"},
        "C3": {"name": "MYSTERY", "kind": "pac", "party": ""},
    }
    lines = [
        gift("C1", "BIG, ANN", 2_000_000),
        gift("C3", "BIG, ANN", 500_000),
        gift("C2", "BLUE, CAL", 1_500_000, employer="BLUE LLC"),
    ]
    rows = extract.build(extract.large_gifts(iter(lines)), cm, {"C1": "REP", "C2": "DEM"})
    seed = extract.write_seed(rows, tmp_path / "top_donors_2024.csv")
    db_path = tmp_path / "pge.db"
    init_db(db_path)
    with GraphDB.open(db_path) as db:
        assert ingest_cycle(db, 2024, seed) == {"donors": 2, "gifts": 3}
        # Loading again replaces the cycle rather than adding to it.
        assert ingest_cycle(db, 2024, seed) == {"donors": 2, "gifts": 3}
    return TestClient(create_app(db_path))


def test_donor_endpoints(client):
    listing = client.get("/donors").json()
    assert (listing["cycle"], listing["total"]) == (2024, 2)
    ann = listing["donors"][0]
    assert (ann["donor_id"], ann["total"]) == ("big-ann", 250_000_000)
    assert (ann["to_rep"], ann["to_dem"], ann["to_unknown"]) == (200_000_000, 0, 50_000_000)

    assert [d["name"] for d in client.get("/donors?lean=dem").json()["donors"]] == ["Cal Blue"]
    assert client.get("/donors?lean=mixed").json()["total"] == 1  # Ann: 80% one way
    assert client.get("/donors?q=blue+llc").json()["total"] == 1

    overview = client.get("/donors/overview").json()
    assert overview["totals"]["donors"] == 2
    assert overview["totals"]["total"] == 400_000_000
    assert overview["committees"][0]["cmte_id"] == "C1"

    detail = client.get("/donors/big-ann").json()
    assert [g["cmte_id"] for g in detail["cycles"][0]["gifts"]] == ["C1", "C3"]
    assert detail["cycles"][0]["gifts"][1]["lean"] is None
    assert client.get("/donors/nobody").status_code == 404
