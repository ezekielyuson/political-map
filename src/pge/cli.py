"""Typer CLI entrypoint.

The single ``pge`` command exposes subcommands grouped by concern. New
subcommands (e.g. ``ingest``) get attached as sub-Typer apps from their own
modules so this file stays small.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv

from pge.graph.db import DEFAULT_DB_PATH, GraphDB, init_db
from pge.resolution import individuals as resolve_individuals_mod
from pge.sources.congress import fetch as congress_fetch
from pge.sources.congress import ingest as congress_ingest
from pge.sources.fec import fetch as fec_fetch
from pge.sources.fec import ingest as fec_ingest
from pge.sources.lda import fetch as lda_fetch
from pge.sources.lda import ingest as lda_ingest

load_dotenv()  # picks up .env at CWD

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Political Graph Engine.")
db_app = typer.Typer(no_args_is_help=True, help="Database lifecycle and inspection.")
ingest_app = typer.Typer(no_args_is_help=True, help="Pull data from a source into the graph.")
app.add_typer(db_app, name="db")
app.add_typer(ingest_app, name="ingest")
extract_app = typer.Typer(
    no_args_is_help=True, help="Rebuild the committed extracts under seeds/ (slow, run by hand)."
)
app.add_typer(extract_app, name="extract")
scan_app = typer.Typer(no_args_is_help=True, help="Recurring scans that add to files under seeds/.")
app.add_typer(scan_app, name="scan")

PathOpt = Annotated[
    Path,
    typer.Option("--path", "-p", help="Path to the SQLite database file."),
]


@db_app.command("init")
def db_init(path: PathOpt = DEFAULT_DB_PATH) -> None:
    """Create the database file and apply the schema. Idempotent."""
    resolved = init_db(path)
    typer.echo(f"initialized {resolved}")


@db_app.command("stats")
def db_stats(path: PathOpt = DEFAULT_DB_PATH) -> None:
    """Print row counts grouped by node kind, edge kind, and evidence type."""
    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)
    with GraphDB.open(path) as db:
        stats = db.stats()
    typer.echo(json.dumps(stats, indent=2, sort_keys=True))


def _parse_since(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise typer.BadParameter("must be YYYY-MM-DD") from exc


@ingest_app.command("fec")
def ingest_fec(
    entity: Annotated[
        str,
        typer.Option(
            "--entity",
            "-e",
            help=(
                "Which FEC entity: committees | candidates | contributions | "
                "bulk-pas2 (no API key needed; downloads PAC->candidate "
                "contributions for the cycle)"
            ),
        ),
    ],
    since: Annotated[
        str | None,
        typer.Option("--since", help="ISO date (YYYY-MM-DD). Falls back to saved cursor."),
    ] = None,
    cycle: Annotated[
        int | None, typer.Option("--cycle", help="Limit to a single election cycle (e.g. 2024).")
    ] = None,
    committee_id: Annotated[
        str | None,
        typer.Option("--committee-id", help="(contributions only) limit to one recipient."),
    ] = None,
    max_pages: Annotated[
        int | None,
        typer.Option("--max-pages", help="Cap pages fetched (useful for sanity runs)."),
    ] = None,
    no_archive: Annotated[
        bool, typer.Option("--no-archive", help="Skip writing raw responses to raw/fec/.")
    ] = False,
    raw_root: Annotated[
        Path,
        typer.Option("--raw-root", help="Where to write raw FEC responses."),
    ] = fec_fetch.DEFAULT_RAW_ROOT,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Pull a slice of FEC data into the graph.

    Examples:
        pge ingest fec --entity committees --since 2024-01-01
        pge ingest fec --entity contributions --committee-id C00123456
    """
    if entity not in {"committees", "candidates", "contributions", "bulk-pas2"}:
        raise typer.BadParameter(
            "--entity must be committees | candidates | contributions | bulk-pas2"
        )
    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)

    since_date = _parse_since(since)
    with GraphDB.open(path) as db:
        result = fec_ingest.ingest(
            db,
            entity=entity,  # type: ignore[arg-type]
            since=since_date,
            cycle=cycle,
            committee_id=committee_id,
            raw_root=raw_root,
            archive=not no_archive,
            max_pages=max_pages,
        )
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("congress")
def ingest_congress(
    entity: Annotated[
        str,
        typer.Option(
            "--entity",
            "-e",
            help="Which Congress entity: members | committees | resolve | bootstrap",
        ),
    ],
    legislators_cache_dir: Annotated[
        Path,
        typer.Option(
            "--legislators-cache",
            help="Directory for the cached congress-legislators YAML.",
        ),
    ] = Path("data/ref"),
    include_historical: Annotated[
        bool,
        typer.Option("--historical", help="Also include legislators-historical.yaml."),
    ] = False,
    current_only: Annotated[
        bool,
        typer.Option(
            "--current-only/--all-members",
            help="(members only) restrict to currently-serving members.",
        ),
    ] = True,
    max_pages: Annotated[
        int | None,
        typer.Option("--max-pages", help="Cap pages fetched (sanity runs)."),
    ] = None,
    no_archive: Annotated[
        bool, typer.Option("--no-archive", help="Skip writing raw responses to raw/congress/.")
    ] = False,
    raw_root: Annotated[
        Path, typer.Option("--raw-root", help="Where to write raw Congress responses."),
    ] = congress_fetch.DEFAULT_RAW_ROOT,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Pull members / committees from Congress.gov, or run a resolve pass.

    Entities:

    * ``members``    -- API ingest of all current members + detail. Needs
                        ``CONGRESS_API_KEY``.
    * ``committees`` -- API ingest of all committees + per-committee
                        member rosters. Needs ``CONGRESS_API_KEY``.
    * ``resolve``    -- merge any FEC-keyed politicians into their
                        bioguide-keyed canonical nodes (no fetching).
    * ``bootstrap``  -- seed Politician nodes from the public
                        congress-legislators YAML. No API key required.
                        Useful for demos and at Docker build time.
    """
    if entity not in {"members", "committees", "resolve", "bootstrap"}:
        raise typer.BadParameter(
            "--entity must be members | committees | resolve | bootstrap"
        )
    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)

    with GraphDB.open(path) as db:
        result = congress_ingest.ingest(
            db,
            entity=entity,  # type: ignore[arg-type]
            legislators_cache_dir=legislators_cache_dir,
            include_historical=include_historical,
            raw_root=raw_root,
            archive=not no_archive,
            max_pages=max_pages,
            current_only=current_only,
        )
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("votes")
def ingest_votes(
    year: Annotated[int, typer.Option("--year", "-y", help="Calendar year, e.g. 2025.")],
    chamber: Annotated[
        str, typer.Option("--chamber", "-c", help="house | senate | both")
    ] = "both",
    limit: Annotated[
        int | None,
        typer.Option("--limit", help="Only the first N roll calls per chamber (sanity runs)."),
    ] = None,
    legislators_cache_dir: Annotated[
        Path,
        typer.Option(
            "--legislators-cache",
            help="Directory with the congress-legislators YAML (maps Senate ids).",
        ),
    ] = Path("data/ref"),
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where downloaded vote XML is kept.")
    ] = Path("data/votes"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Pull roll-call votes from the House Clerk and Senate. No API key.

    Run ``pge ingest congress --entity bootstrap`` first: Senate votes are
    matched to members through the legislators YAML it downloads.
    """
    from pge.sources.votes import ingest as votes_ingest

    if chamber not in {"house", "senate", "both"}:
        raise typer.BadParameter("--chamber must be house | senate | both")
    init_db(path)  # adds the vote tables to databases created before them
    result: dict[str, dict[str, int]] = {}
    with GraphDB.open(path) as db:
        if chamber in {"house", "both"}:
            result["house"] = votes_ingest.ingest_house(
                db, year=year, cache_dir=cache_dir, limit=limit
            )
        if chamber in {"senate", "both"}:
            result["senate"] = votes_ingest.ingest_senate(
                db,
                year=year,
                legislator_files=[
                    legislators_cache_dir / "legislators-current.yaml",
                    legislators_cache_dir / "legislators-historical.yaml",
                ],
                cache_dir=cache_dir,
                limit=limit,
            )
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("officials")
def ingest_officials_cmd(
    source: Annotated[
        Path | None,
        typer.Option(
            "--source",
            help="A local checkout of github.com/openstates/people. Omit to download it.",
        ),
    ] = None,
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where a downloaded copy is unpacked.")
    ] = Path("data/openstates"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load governors, statewide officers, state legislators and mayors
    from the Open States people dataset (CC0). No API key."""
    from pge.sources.openstates import ingest as os_ingest

    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)
    root = source or os_ingest.download(cache_dir)
    with GraphDB.open(path) as db:
        result = os_ingest.ingest_officials(db, root)
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("elections")
def ingest_elections_cmd(
    source: Annotated[
        Path | None,
        typer.Option("--source", help="A local copy of the results CSV. Omit to download."),
    ] = None,
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where the downloaded CSV is kept.")
    ] = Path("data/elections"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load presidential results by state, 1976 onward, from the MIT
    Election Data and Science Lab (CC0). No API key."""
    from pge.sources.elections import ingest as elections_ingest

    init_db(path)  # adds the results table to databases created before it
    csv_path = source or elections_ingest.download(cache_dir / "president.csv")
    with GraphDB.open(path) as db:
        result = elections_ingest.ingest_president(db, csv_path)
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("campaigns")
def ingest_campaigns_cmd(
    cycle: Annotated[
        int, typer.Option("--cycle", help="Even year ending the two-year cycle, e.g. 2024.")
    ],
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where the downloaded FEC files are kept.")
    ] = Path("data/fec_bulk"),
    legislators_cache_dir: Annotated[
        Path,
        typer.Option(
            "--legislators-cache", help="Directory for the cached congress-legislators YAML."
        ),
    ] = Path("data/ref"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load what every federal candidate raised and spent in a cycle, and
    what outside groups spent for or against them. FEC bulk files, no API key."""
    from pge.sources.campaigns import ingest as campaigns_ingest
    from pge.sources.congress.resolve import load_index

    init_db(path)  # adds the campaign tables to databases created before them
    index = load_index(legislators_cache_dir, include_historical=True)
    with GraphDB.open(path) as db:
        result = campaigns_ingest.ingest_cycle(
            db, cycle, dict(index.fec_to_bioguide), cache_dir
        )
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("donors")
def ingest_donors_cmd(
    cycle: Annotated[
        int, typer.Option("--cycle", help="Even year ending the two-year cycle, e.g. 2024.")
    ],
    seed_dir: Annotated[
        Path, typer.Option("--seeds", help="Directory holding the committed donor extracts.")
    ] = Path("seeds/donors"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load the people who gave $1 million or more in a cycle from the
    extract committed under seeds/donors (built by `pge extract donors`)."""
    from pge.sources.donors import ingest as donors_ingest

    seed = donors_ingest.seed_path(cycle, seed_dir)
    if not seed.exists():
        typer.echo(f"no extract at {seed}; run `pge extract donors --cycle {cycle}`", err=True)
        raise typer.Exit(code=1)
    init_db(path)
    with GraphDB.open(path) as db:
        result = donors_ingest.ingest_cycle(db, cycle, seed)
    typer.echo(json.dumps(result, sort_keys=True))


@extract_app.command("donors")
def extract_donors_cmd(
    cycle: Annotated[
        int, typer.Option("--cycle", help="Even year ending the two-year cycle, e.g. 2024.")
    ],
    seed_dir: Annotated[
        Path, typer.Option("--seeds", help="Where the extract is written.")
    ] = Path("seeds/donors"),
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where the downloaded FEC files are kept.")
    ] = Path("data/fec_bulk"),
    rows: Annotated[
        Path | None,
        typer.Option(
            "--rows",
            help="A local copy of itcont.txt (or a pre-filtered part of it) to read "
            "in place of streaming the 4 GB archive.",
        ),
    ] = None,
) -> None:
    """Rebuild a cycle's big-donor extract from the FEC's bulk files.

    Streams about 11 GB of individual contributions and takes several
    minutes, so it is run by hand and the result is committed."""
    from pge.sources.donors import extract
    from pge.sources.donors.ingest import seed_path
    from pge.sources.fec.bulk import _bulk_url, _download

    cm = extract.committees(_download(_bulk_url(cycle, "cm"), cache_dir))
    parties = extract.candidate_parties(_download(_bulk_url(cycle, "cn"), cache_dir))
    leans = extract.committee_leans(_download(_bulk_url(cycle, "oth"), cache_dir), cm, parties)
    lines = rows.open("rb") if rows else extract.remote_lines(cycle)
    result = extract.build(extract.large_gifts(lines), cm, leans)
    out = extract.write_seed(result, seed_path(cycle, seed_dir))
    typer.echo(
        json.dumps(
            {"donors": len({r["donor_key"] for r in result}), "rows": len(result), "path": str(out)}
        )
    )


@ingest_app.command("companies")
def ingest_companies_cmd(
    cycle: Annotated[
        int, typer.Option("--cycle", help="Even year ending the two-year cycle, e.g. 2024.")
    ],
    seed_dir: Annotated[
        Path, typer.Option("--seeds", help="Directory holding the committed extracts.")
    ] = Path("seeds/companies"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load how people at large companies gave, from the extract committed
    under seeds/companies. Run `pge ingest donors` first so that big donors
    are linked to their employers."""
    from pge.sources.companies import ingest as companies_ingest

    if not (seed_dir / f"company_totals_{cycle}.csv").exists():
        typer.echo(f"no extract for {cycle}; run `pge extract companies --cycle {cycle}`", err=True)
        raise typer.Exit(code=1)
    init_db(path)
    with GraphDB.open(path) as db:
        result = companies_ingest.ingest_cycle(
            db, cycle, seed_dir, seed_dir / "companies.csv"
        )
    typer.echo(json.dumps(result, sort_keys=True))


@extract_app.command("disclosures")
def extract_disclosures_cmd(
    years: Annotated[
        list[int] | None, typer.Option("--year", help="Filing years to read (repeatable).")
    ] = None,
    cache: Annotated[
        Path, typer.Option("--cache", help="Where downloaded reports are kept.")
    ] = Path("data/disclosures"),
    legislators_cache_dir: Annotated[
        Path, typer.Option("--legislators-cache", help="Where the legislators YAML is kept.")
    ] = Path("data/ref"),
) -> None:
    """Read House members' trade reports and latest annual reports from the
    House Clerk and write seeds/disclosures. Needs `pdftotext`."""
    from datetime import date

    from pge.sources.congress.resolve import ensure_legislators_yaml
    from pge.sources.disclosures import extract

    (current,) = ensure_legislators_yaml(legislators_cache_dir)
    this_year = date.today().year
    result = extract.build(current, years or [this_year - 1, this_year], cache)
    typer.echo(json.dumps(result, sort_keys=True))


@extract_app.command("companies")
def extract_companies_cmd(
    cycle: Annotated[
        int, typer.Option("--cycle", help="Even year ending the two-year cycle, e.g. 2024.")
    ],
    seed_dir: Annotated[
        Path, typer.Option("--seeds", help="Where the extract is written.")
    ] = Path("seeds/companies"),
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where the downloaded FEC files are kept.")
    ] = Path("data/fec_bulk"),
    rows: Annotated[
        Path | None,
        typer.Option("--rows", help="A local copy of itcont.txt to read in place of streaming."),
    ] = None,
) -> None:
    """Rebuild a cycle's company-giving extract from the FEC's bulk files.

    Streams about 11 GB of individual contributions and takes several
    minutes, so it is run by hand and the result is committed."""
    from pge.sources.companies import extract
    from pge.sources.companies.registry import Matcher
    from pge.sources.donors import extract as donors_extract
    from pge.sources.fec.bulk import PAS2_COLS, _bulk_url, _download, _iter_zip_rows

    matcher = Matcher(seed_dir / "companies.csv")
    cm_zip = _download(_bulk_url(cycle, "cm"), cache_dir)
    cn_zip = _download(_bulk_url(cycle, "cn"), cache_dir)
    cm = donors_extract.committees(cm_zip)
    leans = donors_extract.committee_leans(
        _download(_bulk_url(cycle, "oth"), cache_dir), cm, donors_extract.candidate_parties(cn_zip)
    )
    pas2 = _iter_zip_rows(_download(_bulk_url(cycle, "pas2"), cache_dir), "itpas2.txt", PAS2_COLS)
    lines = rows.open("rb") if rows else donors_extract.remote_lines(cycle)
    # One pass over the stream: keep only the tracked companies' gifts (a
    # small part of the file) so both summaries can read them.
    gifts = [
        g for g in extract.gifts_from_lines(lines, with_state=True) if matcher.match(g[0])
    ]
    pacs = extract.company_pacs(cm_zip, matcher)
    pas2_rows = [[r[c] for c in PAS2_COLS] for r in pas2 if r["CMTE_ID"] in pacs]
    totals, recipients = extract.build(
        ((*g[:5], g[6]) for g in gifts), matcher, cm, leans, pas2_rows, pacs,
        extract.candidates(cn_zip),
    )
    extract.write_seeds(totals, recipients, seed_dir, cycle)
    by_cand, homes = extract.by_candidate(
        gifts, matcher, pas2_rows, pacs,
        extract.committee_candidates(cm_zip), extract.candidate_seats(cn_zip),
    )
    extract.write_candidate_seeds(by_cand, homes, seed_dir, cycle)
    typer.echo(json.dumps({"companies": len({t["slug"] for t in totals})}))


@ingest_app.command("bills")
def ingest_bills_cmd(
    cache_dir: Annotated[
        Path, typer.Option("--cache", help="Where downloaded bill status files are kept.")
    ] = Path("data/bills"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Fetch a description of every bill that has had a roll-call vote:
    title, sponsor, and the Congressional Research Service's summary. No
    API key. Run `pge ingest votes` first."""
    from pge.sources.bills import ingest as bills_ingest

    init_db(path)
    with GraphDB.open(path) as db:
        result = bills_ingest.ingest(db, cache_dir)
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("disclosures")
def ingest_disclosures_cmd(path: PathOpt = DEFAULT_DB_PATH) -> None:
    """Load members' reported trades and holdings from seeds/disclosures."""
    from pge.sources.disclosures import ingest as disclosures

    init_db(path)
    with GraphDB.open(path) as db:
        result = disclosures.ingest(db)
    typer.echo(json.dumps(result, sort_keys=True))


@ingest_app.command("news")
def ingest_news_cmd(
    seed: Annotated[
        Path, typer.Option("--seed", help="The mentions file kept by `pge scan news`.")
    ] = Path("seeds/news/mentions.csv"),
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Load the record of which members the major outlets have named."""
    from pge.sources.news import scan as news

    init_db(path)
    with GraphDB.open(path) as db:
        result = news.ingest(db, seed)
    typer.echo(json.dumps(result, sort_keys=True))


@scan_app.command("news")
def scan_news_cmd(
    seed: Annotated[
        Path, typer.Option("--seed", help="The mentions file to add to.")
    ] = Path("seeds/news/mentions.csv"),
    legislators_cache_dir: Annotated[
        Path, typer.Option("--legislators-cache", help="Where the legislators YAML is kept.")
    ] = Path("data/ref"),
) -> None:
    """Read the major outlets' politics feeds and record which members of
    Congress the new articles name. Meant to run on a schedule."""
    from pge.sources.congress.resolve import ensure_legislators_yaml
    from pge.sources.news import scan as news

    (current,) = ensure_legislators_yaml(legislators_cache_dir)
    typer.echo(json.dumps(news.scan(current, seed), sort_keys=True))


@scan_app.command("executives")
def scan_executives_cmd(
    seed: Annotated[
        Path, typer.Option("--seed", help="The file listing who is tracked besides Congress.")
    ] = Path("seeds/news/executives.csv"),
    work_dir: Annotated[
        Path, typer.Option("--work-dir", help="Where the state data is downloaded.")
    ] = Path("data/ref"),
) -> None:
    """Refresh the list of the President, Vice President and governors that
    the news scan looks for."""
    from pge.sources.news import executives

    typer.echo(json.dumps(executives.refresh(work_dir, seed), sort_keys=True))


@ingest_app.command("lda")
def ingest_lda(
    year: Annotated[
        int | None,
        typer.Option("--year", "-y", help="Filing year (e.g. 2024)."),
    ] = None,
    period: Annotated[
        str | None,
        typer.Option(
            "--period",
            "-q",
            help="Filing period: q1 | q2 | q3 | q4 | h1 | h2.",
        ),
    ] = None,
    since: Annotated[
        str | None,
        typer.Option(
            "--since",
            help="Only filings posted on/after this ISO date. Falls back to saved cursor.",
        ),
    ] = None,
    max_pages: Annotated[
        int | None,
        typer.Option("--max-pages", help="Cap pages fetched (sanity runs)."),
    ] = None,
    no_archive: Annotated[
        bool, typer.Option("--no-archive", help="Skip writing raw responses to raw/lda/.")
    ] = False,
    raw_root: Annotated[
        Path, typer.Option("--raw-root", help="Where to write raw LDA responses."),
    ] = lda_fetch.DEFAULT_RAW_ROOT,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Pull a slice of LDA quarterly filings into the graph.

    Examples:
        pge ingest lda --year 2024 --period q2
        pge ingest lda --since 2024-07-01
    """
    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)

    with GraphDB.open(path) as db:
        result = lda_ingest.ingest(
            db,
            filing_year=year,
            filing_period=period,
            dt_posted_after=since,
            raw_root=raw_root,
            archive=not no_archive,
            max_pages=max_pages,
        )
    typer.echo(json.dumps(result, sort_keys=True))


resolve_app = typer.Typer(no_args_is_help=True, help="Entity resolution.")
ui_app = typer.Typer(no_args_is_help=True, help="Local human-in-the-loop UIs.")
app.add_typer(resolve_app, name="resolve")
app.add_typer(ui_app, name="ui")


@resolve_app.command("individuals")
def resolve_individuals_cmd(
    auto_merge_threshold: Annotated[
        float,
        typer.Option(
            "--auto-merge", help="Score >= this -> merge automatically. (0..1)"
        ),
    ] = 0.95,
    review_threshold: Annotated[
        float,
        typer.Option(
            "--review", help="Score >= this -> queue for human review. (0..1)"
        ),
    ] = 0.80,
    skip_review_apply: Annotated[
        bool,
        typer.Option(
            "--skip-review-apply",
            help="Don't process previously-accepted review_queue rows on this run.",
        ),
    ] = False,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Cluster ``Individual`` nodes; auto-merge confident matches, queue the rest."""
    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)
    with GraphDB.open(path) as db:
        summary = resolve_individuals_mod.resolve_individuals(
            db,
            auto_merge_threshold=auto_merge_threshold,
            review_threshold=review_threshold,
            apply_review_queue=not skip_review_apply,
        )
    typer.echo(
        json.dumps(
            {
                "auto_merged": summary.auto_merged,
                "queued_for_review": summary.queued_for_review,
                "skipped_already_decided": summary.skipped_already_decided,
            },
            sort_keys=True,
        )
    )


@ui_app.command("review")
def ui_review(
    port: Annotated[int, typer.Option("--port", help="Streamlit server port.")] = 8501,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Launch the Streamlit review UI for queued individual-resolution pairs."""
    import os
    import shutil
    import subprocess
    import sys

    if not path.exists():
        typer.echo(f"no database at {path}; run `pge db init` first", err=True)
        raise typer.Exit(code=1)

    streamlit = shutil.which("streamlit")
    cmd = (
        [sys.executable, "-m", "streamlit", "run"]
        if streamlit is None
        else [streamlit, "run"]
    )

    script = Path(__file__).parent / "ui" / "review.py"
    env = os.environ.copy()
    env["PGE_DB_PATH"] = str(path)
    subprocess.run(
        [*cmd, str(script), "--server.port", str(port)],
        env=env,
        check=False,
    )


@app.command("serve")
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", "-P", help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes.")] = False,
    path: PathOpt = DEFAULT_DB_PATH,
) -> None:
    """Run the local-dev FastAPI server."""
    import os

    import uvicorn

    # The module-level ``app`` factory reads PGE_DB_PATH; set it for the child.
    os.environ["PGE_DB_PATH"] = str(path)
    uvicorn.run("pge.api:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
