"""News mentions: matching names, reading feeds, and the heat endpoint."""

from datetime import date

from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.graph.ingest import upsert_node
from pge.schema.nodes import PoliticianNode
from pge.sources.news import scan


def person(bioguide, first, last, kind, nickname=None):
    name = {"first": first, "last": last}
    if nickname:
        name["nickname"] = nickname
    return {"id": {"bioguide": bioguide}, "name": name, "terms": [{"type": kind}]}


LEGISLATORS = [
    person("S1", "Charles", "Schumer", "sen", "Chuck"),
    person("J1", "Mike", "Johnson", "rep"),
    person("J2", "Dusty", "Johnson", "rep"),
    person("J3", "Ron", "Johnson", "sen"),
    person("O1", "Alexandria", "Ocasio-Cortez", "rep"),
]


def test_name_index():
    index = scan.NameIndex(LEGISLATORS)
    assert index.find("Chuck Schumer said") == {"pol:S1"}
    assert index.find("Sen. Schumer said") == {"pol:S1"}
    assert index.find("Sens. Chuck Schumer (D-N.Y.) and Ron Johnson") == {"pol:S1", "pol:J3"}
    # Two House members are called Johnson: a title alone cannot pick one.
    assert index.find("Rep. Johnson voted no") == set()
    assert index.find("Sen. Johnson voted no") == {"pol:J3"}
    assert index.find("Alexandria Ocasio-Cortez's bid") == {"pol:O1"}
    # A last name alone, or part of a longer word, is not a mention.
    assert index.find("Johnson & Johnson shares; the Schumerian era") == set()


FEED = b"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>Budget talks stall</title><link>https://example.test/a?utm=1</link>
<pubDate>Thu, 10 Dec 2026 15:00:00 +0000</pubDate>
<description>Leaders met.</description>
<content:encoded>&lt;p&gt;Chuck Schumer and Mike Johnson met.&lt;/p&gt;</content:encoded></item>
<item><title>No link here</title></item>
</channel></rss>"""


def test_parse_feed_and_merge():
    today = date(2026, 12, 11)
    articles = scan.parse_feed(FEED, "Example", today)
    assert [(a.link, a.published) for a in articles] == [
        ("https://example.test/a", date(2026, 12, 10))
    ]
    index = scan.NameIndex(LEGISLATORS)
    rows = scan.merge([], articles, index, today)
    assert [(r["politician_id"], r["title"]) for r in rows] == [
        ("pol:J1", "Budget talks stall"), ("pol:S1", "Budget talks stall"),
    ]
    # Scanning the same feed again adds nothing.
    assert scan.merge(rows, articles, index, today) == rows
    assert scan.parse_feed(b"not xml", "Example", today) == []


def test_heat_endpoint(tmp_path):
    path = tmp_path / "mentions.csv"
    rows = [
        {"published": d, "outlet": o, "politician_id": p, "title": "t", "link": f"https://x/{i}"}
        for i, (d, o, p) in enumerate(
            [
                ("2026-12-10", "A", "pol:S1"), ("2026-12-09", "B", "pol:S1"),
                ("2026-12-01", "A", "pol:S1"), ("2026-12-02", "A", "pol:J1"),
            ]
        )
    ]
    scan.write_mentions(rows, path)
    db_path = tmp_path / "pge.db"
    init_db(db_path)
    with GraphDB.open(db_path) as db:
        for pid, name, chamber in (("S1", "Chuck Schumer", "senate"), ("J1", "Mike Johnson", "house")):
            upsert_node(
                db,
                PoliticianNode(id=f"pol:{pid}", name=name, bioguide_id=pid, state="NY",
                               chamber=chamber, party="DEM"),
            )
        assert scan.ingest(db, path, tmp_path / "none.csv") == {"mentions": 4, "executives": 0}
    client = TestClient(create_app(db_path))

    heat = client.get("/news/heat?days=5").json()
    assert (heat["first_date"], heat["last_date"], heat["has_prior"]) == (
        "2026-12-01", "2026-12-10", True,
    )
    by = {m["id"]: m for m in heat["members"]}
    assert (by["pol:S1"]["recent"], by["pol:S1"]["prior"], by["pol:S1"]["outlets"]) == (2, 1, 2)
    assert (by["pol:J1"]["recent"], by["pol:J1"]["prior"]) == (0, 1)
    assert client.get("/news/heat?days=14").json()["has_prior"] is False

    news = client.get("/politicians/pol:S1/news").json()
    assert news["total"] == 3 and news["articles"][0]["published"] == "2026-12-10"


EXECUTIVES = [
    {"id": "pol:exec:p", "name": "Donald Trump", "first": "Donald", "nickname": "",
     "last": "Trump", "office": "president", "state": "", "party": "REP"},
    {"id": "pol:V1", "name": "J.D. Vance", "first": "James David", "nickname": "J.D.",
     "last": "Vance", "office": "vice_president", "state": "", "party": "REP"},
    {"id": "pol:os:n", "name": "Gavin Newsom", "first": "Gavin", "nickname": "",
     "last": "Newsom", "office": "governor", "state": "CA", "party": "DEM"},
]


def test_name_index_executives():
    index = scan.NameIndex(LEGISLATORS, EXECUTIVES)
    assert index.find("Gov. Newsom and JD Vance met") == {"pol:os:n", "pol:V1"}
    assert index.find("Vice President Vance spoke") == {"pol:V1"}
    assert index.find("California Governor Gavin Newsom") == {"pol:os:n"}
    # Only the President is matched by surname alone.
    assert index.find("Trump's tariffs, Newsom's reply, Vance's trip") == {"pol:exec:p"}
    assert index.find("Donald Trump Jr. and the Trump Organization") == set()
    assert index.find("Chuck Schumer said") == {"pol:S1"}
