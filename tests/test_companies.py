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
