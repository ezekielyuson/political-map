"""SQLite graph storage layer.

Two tables: ``nodes`` and ``edges``. Both store the full Pydantic model as a
JSON ``payload`` column, with hot fields hoisted into typed columns so we can
index them.

The DB is wrapped in :class:`GraphDB`, a thin context-manager-friendly handle
that other layers depend on. Keeping this surface small is what makes a future
Postgres swap cheap — only this file should know we're on SQLite.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB_PATH = Path("data/pge.db")

# Bumped whenever the schema changes; ``init_db`` writes this into ``meta``
# so we can detect mismatches before they corrupt anything.
SCHEMA_VERSION = 13

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    name          TEXT NOT NULL,
    payload       TEXT NOT NULL,           -- full Pydantic JSON
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);

CREATE TABLE IF NOT EXISTS edges (
    id             TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,
    src_id         TEXT NOT NULL,
    dst_id         TEXT NOT NULL,
    evidence_type  TEXT NOT NULL,
    source_name    TEXT NOT NULL,
    source_id      TEXT NOT NULL,
    as_of_date     TEXT,
    payload        TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY(src_id) REFERENCES nodes(id),
    FOREIGN KEY(dst_id) REFERENCES nodes(id)
);

CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_id);
CREATE INDEX IF NOT EXISTS idx_edges_kind ON edges(kind);
CREATE INDEX IF NOT EXISTS idx_edges_evidence ON edges(evidence_type);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_name, source_id);

CREATE TABLE IF NOT EXISTS external_ids (
    node_id   TEXT NOT NULL,
    source    TEXT NOT NULL,
    ext_id    TEXT NOT NULL,
    PRIMARY KEY (source, ext_id),
    FOREIGN KEY (node_id) REFERENCES nodes(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_external_ids_node ON external_ids(node_id);

CREATE TABLE IF NOT EXISTS ingest_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Entity resolution: ``from_id`` was merged into ``to_id``. Lookups for
-- ``from_id`` should follow the chain to the canonical id.
CREATE TABLE IF NOT EXISTS aliases (
    from_id     TEXT PRIMARY KEY,
    to_id       TEXT NOT NULL,
    source      TEXT NOT NULL,
    confidence  TEXT NOT NULL DEFAULT 'high',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_aliases_to ON aliases(to_id);

-- Entity resolution review queue. Pair (a_id, b_id) is the candidate match;
-- ``status`` is one of: ``pending``, ``accepted`` (merged), ``rejected``
-- (recorded as a do-not-merge). ``decided_by`` and ``decided_at`` are
-- populated when a human acts on the pair. ``score`` is the model's
-- similarity (0.0-1.0). The ``a_id < b_id`` invariant is enforced by
-- :func:`pge.resolution.individuals.canonicalize_pair` so reverse-order
-- duplicates collapse onto the same row.
CREATE TABLE IF NOT EXISTS review_queue (
    a_id        TEXT NOT NULL,
    b_id        TEXT NOT NULL,
    score       REAL NOT NULL,
    features    TEXT NOT NULL,           -- JSON: per-field similarity breakdown
    status      TEXT NOT NULL DEFAULT 'pending',
    decided_by  TEXT,
    decided_at  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (a_id, b_id),
    CHECK (a_id < b_id),
    CHECK (status IN ('pending', 'accepted', 'rejected'))
);

CREATE INDEX IF NOT EXISTS idx_review_queue_status ON review_queue(status);
CREATE INDEX IF NOT EXISTS idx_review_queue_score ON review_queue(score);

-- Roll-call votes. Kept out of ``edges`` for size: see pge.sources.votes.
CREATE TABLE IF NOT EXISTS roll_calls (
    id          TEXT PRIMARY KEY,          -- e.g. h119-1-100, s119-2-12
    chamber     TEXT NOT NULL,             -- house | senate
    congress    INTEGER NOT NULL,
    session     INTEGER NOT NULL,
    number      INTEGER NOT NULL,
    voted_at    TEXT,
    question    TEXT NOT NULL,
    result      TEXT NOT NULL,
    category    TEXT NOT NULL,             -- legislation | nomination | procedural
    measure     TEXT,                      -- e.g. "H.R. 1"
    title       TEXT,
    yeas        INTEGER NOT NULL DEFAULT 0,
    nays        INTEGER NOT NULL DEFAULT 0,
    present     INTEGER NOT NULL DEFAULT 0,
    not_voting  INTEGER NOT NULL DEFAULT 0,
    source_url  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_roll_calls_date ON roll_calls(voted_at);
CREATE INDEX IF NOT EXISTS idx_roll_calls_measure ON roll_calls(congress, measure);

CREATE TABLE IF NOT EXISTS member_votes (
    roll_call_id   TEXT NOT NULL,
    politician_id  TEXT NOT NULL,
    position       TEXT NOT NULL,          -- yea | nay | present | not_voting | other
    PRIMARY KEY (roll_call_id, politician_id),
    FOREIGN KEY (roll_call_id) REFERENCES roll_calls(id) ON DELETE CASCADE
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_member_votes_politician ON member_votes(politician_id);

-- Election results by state (see pge.sources.elections).
CREATE TABLE IF NOT EXISTS state_results (
    office         TEXT NOT NULL,          -- president
    year           INTEGER NOT NULL,
    state          TEXT NOT NULL,          -- USPS code
    dem_votes      INTEGER NOT NULL,
    rep_votes      INTEGER NOT NULL,
    total_votes    INTEGER NOT NULL,
    dem_candidate  TEXT,
    rep_candidate  TEXT,
    source_url     TEXT NOT NULL,
    PRIMARY KEY (office, year, state)
) WITHOUT ROWID;

-- Campaign finance by candidate and two-year cycle (see
-- pge.sources.campaigns). Money is in cents.
CREATE TABLE IF NOT EXISTS campaigns (
    cand_id           TEXT NOT NULL,       -- FEC candidate id
    cycle             INTEGER NOT NULL,    -- even year ending the cycle
    name              TEXT NOT NULL,
    office            TEXT NOT NULL,       -- H | S
    state             TEXT NOT NULL,       -- USPS code
    district          TEXT,
    party             TEXT,
    status            TEXT,                -- incumbent | challenger | open
    receipts          INTEGER NOT NULL,
    disbursements     INTEGER NOT NULL,
    cash_on_hand      INTEGER NOT NULL,
    debt              INTEGER NOT NULL,
    small_individual  INTEGER NOT NULL,    -- gifts of $200 or less
    large_individual  INTEGER NOT NULL,    -- itemized gifts over $200
    pac               INTEGER NOT NULL,
    party_committee   INTEGER NOT NULL,
    self_funded       INTEGER NOT NULL,    -- candidate's own money and loans
    coverage_end      TEXT,
    politician_id     TEXT,                -- node id when the candidate is a member
    source_url        TEXT NOT NULL,
    PRIMARY KEY (cand_id, cycle)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_campaigns_race ON campaigns(cycle, state, office, district);
CREATE INDEX IF NOT EXISTS idx_campaigns_politician ON campaigns(politician_id);

-- Independent expenditures: what each outside group spent to support or
-- oppose a candidate.
CREATE TABLE IF NOT EXISTS outside_spending (
    cand_id       TEXT NOT NULL,
    cycle         INTEGER NOT NULL,
    spender_id    TEXT NOT NULL,           -- FEC committee id
    spender_name  TEXT NOT NULL,
    support       INTEGER NOT NULL,
    oppose        INTEGER NOT NULL,
    source_url    TEXT NOT NULL,
    PRIMARY KEY (cand_id, cycle, spender_id)
) WITHOUT ROWID;

-- Individuals who gave $1 million or more in a cycle (see
-- pge.sources.donors). Money is in cents.
CREATE TABLE IF NOT EXISTS donors (
    donor_id    TEXT NOT NULL,             -- slug of last name + first name
    cycle       INTEGER NOT NULL,
    name        TEXT NOT NULL,
    city        TEXT,
    state       TEXT,
    employer    TEXT,
    occupation  TEXT,
    total       INTEGER NOT NULL,
    to_dem      INTEGER NOT NULL,          -- to committees leaning Democratic
    to_rep      INTEGER NOT NULL,          -- to committees leaning Republican
    to_unknown  INTEGER NOT NULL,          -- lean not established
    committees  INTEGER NOT NULL,
    source_url  TEXT NOT NULL,
    PRIMARY KEY (donor_id, cycle)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS donor_gifts (
    donor_id    TEXT NOT NULL,
    cycle       INTEGER NOT NULL,
    cmte_id     TEXT NOT NULL,
    cmte_name   TEXT NOT NULL,
    cmte_kind   TEXT NOT NULL,             -- candidate | party | super_pac | pac | other
    lean        TEXT,                      -- DEM | REP
    lean_basis  TEXT,                      -- party | candidate | spending
    amount      INTEGER NOT NULL,
    gifts       INTEGER NOT NULL,
    PRIMARY KEY (donor_id, cycle, cmte_id)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_donor_gifts_cmte ON donor_gifts(cycle, cmte_id);

-- How people who work at large companies give, and the companies' own
-- PACs (see pge.sources.companies). Money is in cents.
CREATE TABLE IF NOT EXISTS companies (
    slug    TEXT PRIMARY KEY,
    name    TEXT NOT NULL,
    sector  TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS company_giving (
    slug        TEXT NOT NULL,
    cycle       INTEGER NOT NULL,
    grp         TEXT NOT NULL,             -- exec | staff | pac
    donors      INTEGER NOT NULL,
    donors_dem  INTEGER NOT NULL,          -- people whose money went mostly to that side
    donors_rep  INTEGER NOT NULL,
    gifts       INTEGER NOT NULL,
    to_dem      INTEGER NOT NULL,
    to_rep      INTEGER NOT NULL,
    to_unknown  INTEGER NOT NULL,
    PRIMARY KEY (slug, cycle, grp)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS company_recipients (
    slug          TEXT NOT NULL,
    cycle         INTEGER NOT NULL,
    grp           TEXT NOT NULL,
    recipient_id  TEXT NOT NULL,           -- committee id, or candidate id for grp = pac
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL,
    lean          TEXT,                    -- DEM | REP
    amount        INTEGER NOT NULL,
    gifts         INTEGER NOT NULL,
    PRIMARY KEY (slug, cycle, grp, recipient_id)
) WITHOUT ROWID;

-- Money from a company's people and PAC to each candidate's own campaign
-- (cents), with the seat the candidate is running for.
CREATE TABLE IF NOT EXISTS company_candidates (
    slug      TEXT NOT NULL,
    cycle     INTEGER NOT NULL,
    cand_id   TEXT NOT NULL,
    name      TEXT NOT NULL,
    party     TEXT,
    office    TEXT NOT NULL,               -- H | S | P
    state     TEXT NOT NULL,               -- "US" for presidential candidates
    district  TEXT,
    people    INTEGER NOT NULL,
    pac       INTEGER NOT NULL,
    PRIMARY KEY (slug, cycle, cand_id)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_company_candidates_state ON company_candidates(cycle, state);

-- Where the company's donating employees live.
CREATE TABLE IF NOT EXISTS company_home (
    slug    TEXT NOT NULL,
    cycle   INTEGER NOT NULL,
    state   TEXT NOT NULL,
    amount  INTEGER NOT NULL,
    donors  INTEGER NOT NULL,
    PRIMARY KEY (slug, cycle, state)
) WITHOUT ROWID;

-- People on the big-donor list who named the company as their employer.
CREATE TABLE IF NOT EXISTS company_donors (
    slug      TEXT NOT NULL,
    cycle     INTEGER NOT NULL,
    donor_id  TEXT NOT NULL,
    PRIMARY KEY (slug, cycle, donor_id)
) WITHOUT ROWID;

-- What each voted-on bill does (see pge.sources.bills).
CREATE TABLE IF NOT EXISTS bills (
    congress            INTEGER NOT NULL,
    measure             TEXT NOT NULL,     -- as in roll_calls.measure, e.g. "H.R. 747"
    title               TEXT,
    summary             TEXT,              -- Congressional Research Service, plain text
    summary_stage       TEXT,              -- e.g. "Introduced in House"
    summary_date        TEXT,
    policy_area         TEXT,
    sponsor_id          TEXT,              -- pol:<bioguide>
    sponsor_name        TEXT,
    sponsor_party       TEXT,
    sponsor_state       TEXT,
    cosponsors          INTEGER NOT NULL,
    introduced          TEXT,
    latest_action       TEXT,
    latest_action_date  TEXT,
    url                 TEXT,              -- the bill's page on congress.gov
    source_url          TEXT NOT NULL,
    PRIMARY KEY (congress, measure)
) WITHOUT ROWID;

-- Articles from major outlets that name a member of Congress (see
-- pge.sources.news). One row per article and member.
CREATE TABLE IF NOT EXISTS news_mentions (
    link           TEXT NOT NULL,
    politician_id  TEXT NOT NULL,
    outlet         TEXT NOT NULL,
    published      TEXT NOT NULL,          -- ISO date
    title          TEXT NOT NULL,
    PRIMARY KEY (link, politician_id)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_news_politician ON news_mentions(politician_id, published);

-- Financial disclosure reports filed by House members (House Clerk), and
-- the trades and year-end holdings read from them (pge.sources.disclosures).
-- Dollar figures are the bounds of the reported range.
CREATE TABLE IF NOT EXISTS disclosure_filings (
    doc_id         TEXT PRIMARY KEY,
    politician_id  TEXT NOT NULL,
    kind           TEXT NOT NULL,          -- trades | annual
    year           INTEGER NOT NULL,
    filed          TEXT NOT NULL,          -- ISO date
    url            TEXT NOT NULL,
    readable       INTEGER NOT NULL,       -- 0 for a scanned paper filing
    items          INTEGER NOT NULL
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS disclosure_trades (
    doc_id         TEXT NOT NULL,
    politician_id  TEXT NOT NULL,
    owner          TEXT NOT NULL,          -- self | spouse | joint | dependent
    asset          TEXT NOT NULL,
    ticker         TEXT,
    asset_type     TEXT,
    tx_type        TEXT NOT NULL,          -- purchase | sale | partial_sale | exchange
    tx_date        TEXT NOT NULL,
    notified       TEXT NOT NULL,
    amount_min     INTEGER NOT NULL,
    amount_max     INTEGER,                -- NULL when reported as "over" an amount
    account        TEXT,
    note           TEXT
);

CREATE INDEX IF NOT EXISTS idx_disclosure_trades ON disclosure_trades(politician_id, tx_date);

CREATE TABLE IF NOT EXISTS disclosure_holdings (
    doc_id         TEXT NOT NULL,
    politician_id  TEXT NOT NULL,
    year           INTEGER NOT NULL,
    owner          TEXT NOT NULL,
    asset          TEXT NOT NULL,
    held_in        TEXT,
    ticker         TEXT,
    asset_type     TEXT,
    value_min      INTEGER,
    value_max      INTEGER,
    value_note     TEXT                    -- e.g. "Undetermined"
);

CREATE INDEX IF NOT EXISTS idx_disclosure_holdings ON disclosure_holdings(politician_id);

-- The President, Vice President and governors the news scan also tracks.
CREATE TABLE IF NOT EXISTS news_executives (
    politician_id  TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    office         TEXT NOT NULL,          -- president | vice_president | governor
    state          TEXT,
    party          TEXT
) WITHOUT ROWID;
"""


class GraphDB:
    """Thin wrapper around a sqlite3 connection.

    Use as a context manager to get auto-commit / rollback semantics:

        with GraphDB.open(path) as db:
            db.upsert_node(...)
    """

    def __init__(self, conn: sqlite3.Connection, *, readonly: bool = False) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if not readonly:
            self.conn.execute("PRAGMA journal_mode = WAL")

    @classmethod
    def open(cls, path: Path | str = DEFAULT_DB_PATH, *, readonly: bool = False) -> GraphDB:
        path = Path(path)
        if readonly:
            # For hosts whose filesystem cannot be written (serverless
            # functions). ``immutable`` stops SQLite creating lock or
            # journal files beside the database.
            uri = f"{path.resolve().as_uri()}?mode=ro&immutable=1"
            return cls(
                sqlite3.connect(uri, uri=True, check_same_thread=False), readonly=True
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        # FastAPI runs a sync dependency's setup and the endpoint itself on
        # different worker threads, so the connection must be usable across
        # threads. Each request still gets its own connection.
        return cls(sqlite3.connect(path, check_same_thread=False))

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> GraphDB:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.conn.commit()
        else:
            self.conn.rollback()
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def get_state(self, key: str) -> str | None:
        """Read a value from the ``ingest_state`` key/value table."""
        row = self.conn.execute("SELECT value FROM ingest_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_state(self, key: str, value: str) -> None:
        """Write a value into the ``ingest_state`` key/value table."""
        self.conn.execute(
            """
            INSERT INTO ingest_state(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = datetime('now')
            """,
            (key, value),
        )

    def stats(self) -> dict[str, int | dict[str, int]]:
        """Return high-level row counts grouped by kind."""
        cur = self.conn.cursor()
        node_total = cur.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        edge_total = cur.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        nodes_by_kind = {
            row["kind"]: row["n"]
            for row in cur.execute("SELECT kind, COUNT(*) AS n FROM nodes GROUP BY kind")
        }
        edges_by_kind = {
            row["kind"]: row["n"]
            for row in cur.execute("SELECT kind, COUNT(*) AS n FROM edges GROUP BY kind")
        }
        edges_by_evidence = {
            row["evidence_type"]: row["n"]
            for row in cur.execute(
                "SELECT evidence_type, COUNT(*) AS n FROM edges GROUP BY evidence_type"
            )
        }
        return {
            "nodes_total": node_total,
            "edges_total": edge_total,
            "nodes_by_kind": nodes_by_kind,
            "edges_by_kind": edges_by_kind,
            "edges_by_evidence": edges_by_evidence,
        }


def init_db(path: Path | str = DEFAULT_DB_PATH) -> Path:
    """Create the DB file and apply the schema. Idempotent."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(_SCHEMA_SQL)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            ("schema_version", str(SCHEMA_VERSION)),
        )
        conn.commit()
    return path
