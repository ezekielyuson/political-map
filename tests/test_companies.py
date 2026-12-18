"""Company giving: matching employers, building the extract, and the API."""

import zipfile

import pytest
from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.sources.companies import extract
from pge.sources.companies.ingest import ingest_cycle
from pge.sources.companies.registry import Matcher, normalize

REGISTRY = """slug,name,sector,aliases
acme,Acme,Tech,ACME*;ACME LABS
apple,Apple,Tech,APPLE;APPLE COMPUTER
"""


@pytest.fixture
def registry(tmp_path):
    path = tmp_path / "companies.csv"
    path.write_text(REGISTRY)
    return path


def test_normalize_and_match(registry):
    assert normalize("Goldman, Sachs & Co.") == "GOLDMAN SACHS AND"
    assert normalize("Acme Holdings, Inc.") == "ACME"
    m = Matcher(registry)
    assert m.match("ACME CLOUD SERVICES LLC") == "acme"  # prefix alias
    assert m.match("Apple Inc.") == "apple"
    assert m.match("APPLE VALLEY SCHOOL DISTRICT") is None  # exact-only alias
    assert m.match("PINEAPPLE") is None


def test_is_executive():
    assert extract.is_executive("CEO")
    assert extract.is_executive("Chief Technology Officer")
    assert extract.is_executive("PRESIDENT AND FOUNDER")
    assert extract.is_executive("MANAGING DIRECTOR")
    assert not extract.is_executive("VICE PRESIDENT")
    assert not extract.is_executive("EXECUTIVE ASSISTANT")
    assert not extract.is_executive("SOFTWARE ENGINEER")


def test_company_pacs_uses_sponsor_or_name(tmp_path, registry):
    def row(cid, name, kind, sponsor):
        p = [""] * 15
        p[0], p[1], p[9], p[13] = cid, name, kind, sponsor
        return "|".join(p) + "\n"

    path = tmp_path / "cm.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "cm.txt",
            row("C1", "GOOD GOVERNMENT FUND", "Q", "ACME INC")
            + row("C2", "APPLE INC. POLITICAL ACTION COMMITTEE", "Q", "")
            + row("C3", "ACME FOR CONGRESS", "H", "")
            + row("C4", "SOMETHING ELSE PAC", "Q", "NONE"),
        )
    assert extract.company_pacs(path, Matcher(registry)) == {"C1": "acme", "C2": "apple"}


def build(registry):
    cm = {
        "CD": {"name": "DEM PARTY", "kind": "party", "party": "DEM"},
        "CR": {"name": "GOP SUPER PAC", "kind": "super_pac", "party": ""},
    }
    gifts = [
        ("ACME", "ENGINEER", "CD", 500, "15", "A, ANN"),
        ("ACME INC", "ENGINEER", "CD", 300, "15", "A, ANN"),
        ("ACME", "ENGINEER", "CD", 200, "15", "B, BOB"),
        ("ACME", "ENGINEER", "CD", -100, "22Y", "B, BOB"),  # refund
        ("ACME", "ANALYST", "CR", 400, "15", "C, CY"),
        ("ACME", "CEO", "CR", 50000, "10", "D, DEE"),
        ("ACME", "ENGINEER", "CPAC", 999, "15", "A, ANN"),  # own PAC: left out
        ("OTHER CO", "CEO", "CD", 9999, "15", "E, EVE"),
    ]
    pas2 = [
        ["CPAC", "", "", "", "", "24K", "", "", "", "", "", "", "", "", "5000", "", "H1"]
        + [""] * 5,
        ["CPAC", "", "", "", "", "24K", "", "", "", "", "", "", "", "", "2500", "", "H2"]
        + [""] * 5,
        ["CPAC", "", "", "", "", "24A", "", "", "", "", "", "", "", "", "9", "", "H2"] + [""] * 5,
    ]
    return extract.build(
        gifts, Matcher(registry), cm, {"CD": "DEM", "CR": "REP"}, pas2,
        {"CPAC": "acme"}, {"H1": ("Rae Red", "REP"), "H2": ("Bo Blue", "DEM")},
    )


def test_build(registry):
    totals, recipients = build(registry)
    by = {(t["slug"], t["grp"]): t for t in totals}
    staff = by[("acme", "staff")]
    assert (staff["to_dem"], staff["to_rep"], staff["donors"]) == (900, 400, 3)
    assert (staff["donors_dem"], staff["donors_rep"]) == (2, 1)
    assert by[("acme", "exec")]["to_rep"] == 50000
    pac = by[("acme", "pac")]
    assert (pac["to_dem"], pac["to_rep"]) == (2500, 5000)
    names = [r["name"] for r in recipients if r["grp"] == "pac"]
    assert names == ["Rae Red", "Bo Blue"]


def test_endpoints(tmp_path, registry):
    totals, recipients = build(registry)
    extract.write_seeds(totals, recipients, tmp_path, 2024)
    db_path = tmp_path / "pge.db"
    init_db(db_path)
    with GraphDB.open(db_path) as db:
        result = ingest_cycle(db, 2024, tmp_path, registry)
    assert result["companies"] == 1
    client = TestClient(create_app(db_path))

    listing = client.get("/companies").json()
    assert listing["cycle"] == 2024
    assert [c["slug"] for c in listing["companies"]] == ["acme"]  # Apple has no gifts
    acme = listing["companies"][0]
    assert acme["staff"]["total"] == 130000  # cents
    assert acme["staff"]["lean"] is None  # three donors: too few to place
    assert acme["people"]["donors"] == 4

    detail = client.get("/companies/acme").json()
    cycle = detail["cycles"][0]
    assert cycle["recipients"]["staff"][0]["name"] == "DEM PARTY"
    assert cycle["recipients"]["pac"][0]["recipient_id"] == "H1"
    assert client.get("/companies/nope").status_code == 404


def by_candidate(registry):
    gifts = [
        ("ACME", "ENGINEER", "CH1", 500, "15", "WV", "A, ANN"),
        ("ACME", "ENGINEER", "CH1", 300, "15", "CA", "B, BOB"),
        ("ACME", "ENGINEER", "CH1", -100, "22Y", "CA", "B, BOB"),  # refund
        ("ACME", "CEO", "CP1", 1000, "15", "CA", "D, DEE"),  # presidential
        ("ACME", "ENGINEER", "CPARTY", 700, "15", "CA", "B, BOB"),  # not a candidate
        ("ACME", "ENGINEER", "CPAC", 999, "15", "CA", "A, ANN"),  # own PAC: left out
        ("OTHER CO", "CEO", "CH1", 9999, "15", "WV", "E, EVE"),
    ]
    pas2 = [
        ["CPAC"] + [""] * 4 + ["24K"] + [""] * 8 + ["5000", "", "H1"] + [""] * 5,
        ["CPAC"] + [""] * 4 + ["24K"] + [""] * 8 + ["2500", "", "S2"] + [""] * 5,
        ["CPAC"] + [""] * 4 + ["24A"] + [""] * 8 + ["9", "", "S2"] + [""] * 5,
    ]
    seats = {
        "H1": {"name": "Rae Red", "party": "REP", "office": "H", "state": "WV", "district": "01"},
        "S2": {"name": "Bo Blue", "party": "DEM", "office": "S", "state": "WV", "district": "00"},
        "P1": {"name": "Pat Prez", "party": "DEM", "office": "P", "state": "US", "district": "00"},
    }
    return extract.by_candidate(
        gifts, Matcher(registry), pas2, {"CPAC": "acme"}, {"CH1": "H1", "CP1": "P1"}, seats
    )


def test_gifts_from_lines_with_state():
    line = b"C1|N|Q1|P|1|15|IND|DOE, JO|CITY|WV|25301|ACME|ENGINEER|01012025|250|||||\n"
    assert list(extract.gifts_from_lines([line])) == [
        ("ACME", "ENGINEER", "C1", 250, "15", "DOE, JO")
    ]
    assert list(extract.gifts_from_lines([line], with_state=True)) == [
        ("ACME", "ENGINEER", "C1", 250, "15", "WV", "DOE, JO")
    ]


def test_by_candidate(registry):
    rows, homes = by_candidate(registry)
    got = {r["cand_id"]: (r["people"], r["pac"]) for r in rows}
    assert got == {"H1": (700, 5000), "P1": (1000, 0), "S2": (0, 2500)}
    assert {(h["state"], h["amount"], h["donors"]) for h in homes} == {
        ("WV", 500, 1), ("CA", 1900, 2),
    }


def test_map_endpoints(tmp_path, registry):
    totals, recipients = build(registry)
    extract.write_seeds(totals, recipients, tmp_path, 2024)
    extract.write_candidate_seeds(*by_candidate(registry), tmp_path, 2024)
    db_path = tmp_path / "pge.db"
    init_db(db_path)
    with GraphDB.open(db_path) as db:
        assert ingest_cycle(db, 2024, tmp_path, registry)["candidates"] == 3
    client = TestClient(create_app(db_path))

    data = client.get("/companies/map").json()
    assert data["cycle"] == 2024
    assert data["presidential"] == 100000  # cents; kept off the state map
    assert [s["state"] for s in data["states"]] == ["WV"]
    wv = data["states"][0]
    assert (wv["amount"], wv["people"], wv["pac"]) == (820000, 70000, 750000)
    assert (wv["to_dem"], wv["to_rep"], wv["candidates"]) == (250000, 570000, 2)
    assert wv["share"] is None  # no campaign totals loaded to compare against
    assert client.get("/companies/map?slug=nope").status_code == 404
    one = client.get("/companies/map?slug=acme").json()
    assert one["company"]["slug"] == "acme"
    assert {h["state"] for h in one["home"]} == {"WV", "CA"}

    state = client.get("/companies/states/wv").json()
    assert state["total"] == 820000
    assert state["companies"][0]["slug"] == "acme"
    assert [c["name"] for c in state["candidates"]] == ["Rae Red", "Bo Blue"]
    assert client.get("/companies/states/ZZ").json()["total"] == 0
