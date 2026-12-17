"""Presidential results by state."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from pge.api.app import create_app
from pge.graph.db import GraphDB, init_db
from pge.sources.elections.ingest import ingest_president, parse_president

SAMPLE = Path(__file__).parent / "fixtures" / "elections" / "president_sample.csv"


def test_parse_sums_fusion_lines_per_candidate() -> None:
    results = {(r.year, r.state): r for r in parse_president(SAMPLE.read_text())}
    assert len(results) == 9  # 3 states x 3 elections
    ny = results[(2016, "NY")]
    # Clinton: Democratic + Working Families + Women's Equality lines.
    assert ny.dem_votes == 4379789 + 140041 + 36294
    # Trump: Republican + Conservative lines.
    assert ny.rep_votes == 2527142 + 292392
    assert ny.dem_candidate == "Hillary Clinton"
    assert ny.rep_candidate == "Donald J. Trump"
    assert ny.total_votes == 7802084


def test_presidential_results_api(tmp_path: Path) -> None:
    path = tmp_path / "pge.db"
    init_db(path)
    with GraphDB.open(path) as db:
        assert ingest_president(db, SAMPLE) == {"state_results": 9, "elections": 3}
        # Idempotent.
        assert ingest_president(db, SAMPLE)["state_results"] == 9
    body = TestClient(create_app(path)).get("/elections/president").json()
    assert body["years"] == [2016, 2020, 2024]
    assert set(body["states"]) == {"AZ", "FL", "NY"}
    az = {r["year"]: r for r in body["states"]["AZ"]}
    assert [az[y]["winner"] for y in (2016, 2020, 2024)] == ["REP", "DEM", "REP"]
    assert az[2016]["shift"] is None
    # 2020: Biden 1,672,143 vs Trump 1,661,686 of 3,387,326.
    assert az[2020]["margin"] == 0.31
    assert az[2020]["shift"] == round(az[2020]["margin"] - az[2016]["margin"], 2)
    assert len(body["national"]) == 3


def test_presidential_results_empty_without_data(tmp_path: Path) -> None:
    path = tmp_path / "pge.db"
    init_db(path)
    body = TestClient(create_app(path)).get("/elections/president").json()
    assert body == {"years": [], "national": [], "states": {}, "source_url": None}
