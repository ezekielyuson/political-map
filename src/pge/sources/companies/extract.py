"""Build the company-giving extract from the FEC's bulk files.

For each company in the registry, per two-year cycle:

* **People who work there.** Every itemized gift in the individual
  contributions file whose donor named the company as their employer,
  split into people who reported a top title ("CEO", "president",
  "founder", "chief ... officer", "partner", "managing director") and
  everyone else. Each gift counts for
  the side its receiving committee works for (see
  ``pge.sources.donors.extract.committee_leans``).
* **The company's PAC.** Contributions to candidates from committees whose
  sponsor ("connected organization") is the company, split by the
  candidate's party.

Limits worth knowing:

* Employer is whatever the donor typed. Spellings outside the registry's
  aliases are missed, and nothing verifies that the donor works there.
* Only itemized gifts appear in the file: in practice, people who gave
  one committee more than $200. Smaller donors are not counted.
* Gifts passed through ActBlue or WinRed are counted once, at the
  committee that received them.

Like the donor extract this reads about 11 GB per cycle, so it is run by
hand (``pge extract companies``) and the result committed under
``seeds/companies``.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path

from pge.sources.campaigns.ingest import display_name
from pge.sources.companies.registry import Matcher
from pge.sources.donors.extract import _CONDUIT_SIDE

TOP_RECIPIENTS = 20
_EXEC = re.compile(
    r"\b(CEO|CFO|COO|CTO|CHIEF|FOUNDER|CO-FOUNDER|COFOUNDER|CHAIRMAN|CHAIRWOMAN|CHAIRPERSON|"
    r"OWNER|PARTNER|MANAGING DIRECTOR|PRINCIPAL|INVESTOR|VENTURE CAPITALIST)\b"
    r"|(?<!VICE )(?<!V )\bPRESIDENT\b|^(SENIOR )?EXECUTIVE$"
)
TOTAL_FIELDS = [
    "slug", "grp", "donors", "donors_dem", "donors_rep", "gifts", "to_dem", "to_rep", "to_unknown",
]
RECIPIENT_FIELDS = ["slug", "grp", "recipient_id", "name", "kind", "lean", "amount", "gifts"]

# (employer, occupation, committee id, dollars, transaction type, donor name)
Gift = tuple[str, str, str, int, str, str]


def is_executive(occupation: str) -> bool:
    return bool(_EXEC.search(occupation.upper()))


def gifts_from_lines(lines: Iterable[bytes]) -> Iterator[Gift]:
    """Individuals' gifts from ``itcont.txt``, memo and conduit rows dropped."""
    for line in lines:
        p = line.split(b"|", 19)
        if len(p) < 19 or p[6] != b"IND" or p[18] == b"X" or not p[11].strip():
            continue
        kind = p[5].decode()
        if kind in _CONDUIT_SIDE:
            continue
        try:
            amount = int(p[14])
        except ValueError:
            continue
        yield (
            p[11].decode("latin-1"), p[12].decode("latin-1"), p[0].decode(),
            amount, kind, p[7].decode("latin-1"),
        )


def candidates(cn_zip: Path) -> dict[str, tuple[str, str]]:
    """Candidate id -> (display name, party) from the candidate master file."""
    out = {}
    with zipfile.ZipFile(cn_zip) as archive, archive.open(archive.namelist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            p = line.split("|", 3)
            if len(p) > 2:
                out[p[0]] = (display_name(p[1]), p[2].strip())
    return out


_PAC_TAIL = re.compile(
    r"\s+(POLITICAL ACTION|PAC\b|SEPARATE SEGREGATED|EMPLOYEES|EMPLOYEE|FEDERAL PAC|"
    r"GOOD GOVERNMENT|PARTNERS/PRINCIPALS).*$"
)


def company_pacs(cm_zip: Path, matcher: Matcher) -> dict[str, str]:
    """Committee id -> company slug, for PACs a registry company sponsors.

    The sponsor is the committee's "connected organization" where the
    filing names one, otherwise the start of the PAC's own name
    ("VERIZON COMMUNICATIONS, INC. POLITICAL ACTION COMMITTEE").
    """
    out = {}
    with zipfile.ZipFile(cm_zip) as archive, archive.open(archive.namelist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            p = line.rstrip("\n").split("|")
            # Separate segregated funds and other PACs, not candidates' or parties'.
            if len(p) <= 13 or p[9] not in {"Q", "N"}:
                continue
            sponsor = p[13].strip()
            if sponsor in {"", "NONE"}:
                sponsor = _PAC_TAIL.sub("", p[1].upper())
            slug = matcher.match(sponsor)
            if slug:
                out[p[0]] = slug
    return out


class _Tally:
    def __init__(self) -> None:
        self.sides: Counter[str] = Counter()
        self.gifts = 0
        # donor -> [dollars to the Democratic side, to the Republican side]
        self.donors: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        self.recipients: dict[str, list[int]] = defaultdict(lambda: [0, 0])

    def add(self, recipient: str, side: str, amount: int, donor: str) -> None:
        self.sides[side] += amount
        self.gifts += 1
        mine = self.donors[donor]
        if side:
            mine[0 if side == "DEM" else 1] += amount
        slot = self.recipients[recipient]
        slot[0] += amount
        slot[1] += 1


def build(
    gifts: Iterable[Gift],
    matcher: Matcher,
    cm: dict[str, dict[str, str]],
    leans: dict[str, str],
    pas2_rows: Iterable[list[str]] = (),
    pacs: dict[str, str] | None = None,
    cands: dict[str, tuple[str, str]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Totals and top recipients per (company, group).

    Groups: ``exec`` and ``staff`` (individuals, by reported title) and
    ``pac`` (the company's PAC, to candidates).
    """
    tallies: dict[tuple[str, str], _Tally] = defaultdict(_Tally)
    pacs, cands = pacs or {}, cands or {}
    for employer, occupation, cmte, amount, kind, donor in gifts:
        slug = matcher.match(employer)
        # Payroll gifts to the company's own PAC are left out here: that
        # money is counted where the PAC gives it to candidates.
        if slug is None or pacs.get(cmte) == slug:
            continue
        if kind.startswith("2") and kind.endswith("Y"):
            amount = -abs(amount)  # refund
        group = "exec" if is_executive(occupation) else "staff"
        tallies[(slug, group)].add(cmte, leans.get(cmte, ""), amount, donor.upper().strip())

    for p in pas2_rows:
        slug = pacs.get(p[0])
        # 24K: a contribution to a candidate's committee.
        if slug is None or len(p) < 20 or p[5] != "24K" or p[19] == "X":
            continue
        try:
            amount = int(p[14])
        except ValueError:
            continue
        party = cands.get(p[16], ("", ""))[1]
        side = {"DEM": "DEM", "DFL": "DEM", "REP": "REP"}.get(party, "")
        tallies[(slug, "pac")].add(p[16], side, amount, p[0])

    totals, recipients = [], []
    for (slug, group), t in sorted(tallies.items()):
        totals.append(
            {
                "slug": slug, "grp": group, "donors": len(t.donors),
                # People whose money went mostly one way.
                "donors_dem": sum(1 for d, r in t.donors.values() if d > r),
                "donors_rep": sum(1 for d, r in t.donors.values() if r > d),
                "gifts": t.gifts,
                "to_dem": t.sides["DEM"], "to_rep": t.sides["REP"], "to_unknown": t.sides[""],
            }
        )
        ranked = sorted(t.recipients.items(), key=lambda kv: -kv[1][0])[:TOP_RECIPIENTS]
        for rid, (amount, count) in ranked:
            if amount <= 0:
                continue
            if group == "pac":
                name, party = cands.get(rid, (rid, ""))
                kind = "candidate"
                lean = {"DEM": "DEM", "DFL": "DEM", "REP": "REP"}.get(party, "")
            else:
                info = cm.get(rid, {"name": rid, "kind": "other"})
                name, kind, lean = info["name"], info["kind"], leans.get(rid, "")
            recipients.append(
                {
                    "slug": slug, "grp": group, "recipient_id": rid, "name": name,
                    "kind": kind, "lean": lean, "amount": amount, "gifts": count,
                }
            )
    return totals, recipients


def write_seeds(totals: list[dict], recipients: list[dict], seed_dir: Path, cycle: int) -> None:
    seed_dir.mkdir(parents=True, exist_ok=True)
    for name, fields, rows in (
        (f"company_totals_{cycle}.csv", TOTAL_FIELDS, totals),
        (f"company_recipients_{cycle}.csv", RECIPIENT_FIELDS, recipients),
    ):
        with (seed_dir / name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
