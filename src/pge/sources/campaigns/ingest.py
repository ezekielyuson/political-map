"""Load FEC candidate summaries and independent expenditures.

Two files per two-year cycle, both published by the FEC without a key:

* ``candidate_summary_{cycle}.csv`` -- one row per candidate: money raised,
  spent and on hand, and receipts split by source.
* ``independent_expenditure_{cycle}.csv`` -- one row per expenditure by an
  outside group (super PACs, party committees, nonprofits) made to support
  or oppose a candidate without coordinating with them.

Only House and Senate races are loaded. Presidential committees move money
through joint fundraising committees and transfers that these two files do
not untangle (two candidates can share one committee, and a campaign's
receipts can sit under a different committee entirely), so their totals
would mislead.

Money is stored in cents.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from pge.graph.db import GraphDB
from pge.sources.fec.bulk import _download

_BASE = "https://www.fec.gov/files/bulk-downloads"
_STATUS = {"INCUMBENT": "incumbent", "CHALLENGER": "challenger", "OPEN": "open"}
_SUFFIXES = {"JR", "SR", "II", "III", "IV"}
_TITLES = {"MR", "MRS", "MS", "DR", "HON", "REP", "SEN"}


def summary_url(cycle: int) -> str:
    return f"{_BASE}/{cycle}/candidate_summary_{cycle}.csv"


def expenditures_url(cycle: int) -> str:
    return f"{_BASE}/{cycle}/independent_expenditure_{cycle}.csv"


@dataclass
class Campaign:
    cand_id: str
    cycle: int
    name: str
    office: str  # H | S
    state: str  # USPS code
    district: str | None
    party: str | None
    status: str | None  # incumbent | challenger | open
    receipts: int
    disbursements: int
    cash_on_hand: int
    debt: int
    small_individual: int  # gifts of $200 or less, reported only as a total
    large_individual: int  # itemized gifts over $200
    pac: int
    party_committee: int
    self_funded: int  # the candidate's own contributions and loans
    coverage_end: str | None


@dataclass
class OutsideSpender:
    cand_id: str
    cycle: int
    spender_id: str
    spender_name: str
    support: int
    oppose: int


def _cents(value: str | None) -> int:
    try:
        return round(float(value or 0) * 100)
    except ValueError:
        return 0


def display_name(raw: str) -> str:
    """``"CARL, JERRY LEE, JR"`` -> ``"Jerry Lee Carl Jr."``."""
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return raw.strip()
    last = parts[0]
    rest = " ".join(parts[1:]).replace(".", "").split()
    suffix = [w for w in rest if w.upper() in _SUFFIXES]
    given = [w for w in rest if w.upper() not in _SUFFIXES | _TITLES]

    def cap(part: str) -> str:
        lead = len(part) - len(part.lstrip("'\"("))  # a quoted nickname
        part = part[:lead] + part[lead : lead + 1].upper() + part[lead + 1 :].lower()
        if part.startswith("Mc") and len(part) > 3:
            part = "Mc" + part[2].upper() + part[3:]
        return part

    def case(word: str) -> str:
        if word.upper() in {"II", "III", "IV"}:
            return word.upper()
        return "-".join(cap(p) for p in word.split("-"))

    words = [case(w) for w in given] + [case(w) for w in last.split()]
    name = " ".join(words)
    if suffix:
        s = case(suffix[0])
        name += f" {s}." if s in {"Jr", "Sr"} else f" {s}"
    return name


def _iso_date(value: str) -> str | None:
    """``12/31/2024`` -> ``2024-12-31``."""
    try:
        month, day, year = value.split("/")
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    except ValueError:
        return None


def parse_summaries(path: Path, cycle: int) -> list[Campaign]:
    """Candidates that reported raising or spending anything."""
    out = []
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            receipts = _cents(row.get("Total_Receipt"))
            spent = _cents(row.get("Total_Disbursement"))
            office = (row.get("Cand_Office") or "").strip()
            if office not in {"H", "S"} or (receipts <= 0 and spent <= 0):
                continue
            party = (row.get("Cand_Party_Affiliation") or "").strip().upper() or None
            district = (row.get("Cand_Office_Dist") or "").strip()
            out.append(
                Campaign(
                    cand_id=row["Cand_Id"].strip(),
                    cycle=cycle,
                    name=display_name(row.get("Cand_Name") or ""),
                    office=office,
                    state=(row.get("Cand_Office_St") or "").strip(),
                    district=district if office == "H" and district else None,
                    party="DEM" if party == "DFL" else party,
                    status=_STATUS.get(
                        (row.get("Cand_Incumbent_Challenger_Open_Seat") or "").strip().upper()
                    ),
                    receipts=receipts,
                    disbursements=spent,
                    cash_on_hand=_cents(row.get("Cash_On_Hand_COP")),
                    debt=_cents(row.get("Debt_Owed_By_Committee")),
                    small_individual=_cents(row.get("Individual_Unitemized_Contribution")),
                    large_individual=_cents(row.get("Individual_Itemized_Contribution")),
                    pac=_cents(row.get("Other_Committee_Contribution")),
                    party_committee=_cents(row.get("Party_Committee_Contribution")),
                    self_funded=_cents(row.get("Cand_Contribution")) + _cents(row.get("Cand_Loan")),
                    coverage_end=_iso_date(row.get("Coverage_End_Date") or ""),
                )
            )
    return out


def latest_expenditures(path: Path) -> list[dict]:
    """Every independent expenditure row, counted once.

    Filers amend their reports, and an amendment repeats the transaction
    under the same id. Only the latest filing of each transaction is kept.
    """
    latest: dict[tuple[str, str], tuple[int, dict]] = {}
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        for n, row in enumerate(csv.DictReader(f)):
            cand = (row.get("cand_id") or "").strip()
            side = (row.get("sup_opp") or "").strip().upper()
            spender = (row.get("spe_id") or "").strip()
            if not cand or not spender or side not in {"S", "O"}:
                continue
            try:
                filing = int(row.get("file_num") or 0)
            except ValueError:
                filing = 0
            # Transactions without an id cannot be amended in place.
            key = (spender, (row.get("tran_id") or "").strip() or f"row{n}")
            if key not in latest or filing >= latest[key][0]:
                latest[key] = (filing, row)
    return [row for _, row in latest.values()]


def parse_expenditures(path: Path, cycle: int) -> list[OutsideSpender]:
    """Total spent for and against each candidate, per spender."""
    totals: dict[tuple[str, str], list] = defaultdict(lambda: ["", 0, 0])
    for row in latest_expenditures(path):
        slot = totals[(row["cand_id"].strip(), row["spe_id"].strip())]
        slot[0] = (row.get("spe_nam") or "").strip() or slot[0]
        slot[1 if row["sup_opp"].strip().upper() == "S" else 2] += _cents(row.get("exp_amo"))
    return [
        OutsideSpender(cand, cycle, spender, name, support, oppose)
        for (cand, spender), (name, support, oppose) in totals.items()
        if support > 0 or oppose > 0
    ]


def merge_shared_committees(
    campaigns: list[Campaign],
    spenders: list[OutsideSpender],
    fec_to_bioguide: dict[str, str],
) -> tuple[list[Campaign], list[OutsideSpender]]:
    """Fold duplicate candidate ids into one campaign.

    The FEC sometimes issues one person two candidate ids that report the
    same committee, so the same money appears twice. Rows for the same seat
    with identical totals of $10,000 or more are treated as one campaign: the id with the most
    outside spending recorded against it is kept (a sitting member's id
    wins ties) and spending aimed at the other ids is moved onto it.
    """
    outside: dict[str, int] = defaultdict(int)
    for s in spenders:
        outside[s.cand_id] += s.support + s.oppose

    groups: dict[tuple, list[Campaign]] = defaultdict(list)
    for c in campaigns:
        groups[
            (c.office, c.state, c.district, c.receipts, c.disbursements, c.cash_on_hand)
        ].append(c)

    kept: list[Campaign] = []
    alias: dict[str, str] = {}
    for key, group in groups.items():
        # Tiny campaigns can match by coincidence (two people who each
        # raised and spent exactly $5,000), so only larger ones are merged.
        if len(group) == 1 or key[3] < 1_000_000:
            kept.extend(group)
            continue
        keeper = max(group, key=lambda c: (outside[c.cand_id], c.cand_id in fec_to_bioguide))
        kept.append(keeper)
        alias.update({c.cand_id: keeper.cand_id for c in group if c is not keeper})
    if not alias:
        return campaigns, spenders

    merged: dict[tuple[str, str], OutsideSpender] = {}
    for s in spenders:
        cand = alias.get(s.cand_id, s.cand_id)
        slot = merged.setdefault(
            (cand, s.spender_id), OutsideSpender(cand, s.cycle, s.spender_id, s.spender_name, 0, 0)
        )
        slot.support += s.support
        slot.oppose += s.oppose
    return kept, list(merged.values())


def write(
    db: GraphDB,
    cycle: int,
    campaigns: list[Campaign],
    spenders: list[OutsideSpender],
    fec_to_bioguide: dict[str, str],
) -> dict[str, int]:
    """Replace everything stored for ``cycle``."""
    campaigns, spenders = merge_shared_committees(campaigns, spenders, fec_to_bioguide)
    known = {
        r[0]: r[1]
        for r in db.conn.execute("SELECT id, name FROM nodes WHERE kind = 'Politician'")
    }
    db.conn.execute("DELETE FROM campaigns WHERE cycle = ?", (cycle,))
    db.conn.execute("DELETE FROM outside_spending WHERE cycle = ?", (cycle,))

    linked = 0
    rows = []
    for c in campaigns:
        bioguide = fec_to_bioguide.get(c.cand_id)
        politician = f"pol:{bioguide}" if bioguide and f"pol:{bioguide}" in known else None
        linked += politician is not None
        # A sitting member goes by the name used everywhere else on the site,
        # not the legal name on the filing ("Rafael Edward Ted Cruz").
        name = known[politician] if politician else c.name
        rows.append(
            (
                c.cand_id, c.cycle, name, c.office, c.state, c.district, c.party, c.status,
                c.receipts, c.disbursements, c.cash_on_hand, c.debt, c.small_individual,
                c.large_individual, c.pac, c.party_committee, c.self_funded, c.coverage_end,
                politician, summary_url(cycle),
            )
        )
    db.conn.executemany(
        f"INSERT INTO campaigns VALUES ({', '.join('?' * 20)})", rows
    )
    # Spending is kept only when its target is a candidate with a real
    # campaign on file. That drops presidential races and the prank filings
    # that report billions spent on candidates who never raised a dollar.
    running = {c.cand_id for c in campaigns}
    kept = [s for s in spenders if s.cand_id in running]
    db.conn.executemany(
        "INSERT INTO outside_spending VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (s.cand_id, s.cycle, s.spender_id, s.spender_name, s.support, s.oppose,
             expenditures_url(cycle))
            for s in kept
        ],
    )
    return {"campaigns": len(rows), "linked_to_members": linked, "outside_spenders": len(kept)}


def ingest_cycle(
    db: GraphDB,
    cycle: int,
    fec_to_bioguide: dict[str, str],
    cache_dir: Path = Path("data/fec_bulk"),
) -> dict[str, int]:
    summaries = _download(summary_url(cycle), cache_dir)
    expenditures = _download(expenditures_url(cycle), cache_dir)
    return write(
        db,
        cycle,
        parse_summaries(summaries, cycle),
        parse_expenditures(expenditures, cycle),
        fec_to_bioguide,
    )
