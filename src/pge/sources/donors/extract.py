"""Build the big-donor extract from the FEC's individual contributions file.

The source file lists every itemized gift by an individual: about 11 GB of
text per cycle. Reading it takes several minutes, far too long to repeat
on every deploy, so this step is run by hand (``pge extract donors``) and
its small result is committed under ``seeds/donors``. The deploy loads
that file.

How a donor's total is built:

* Only gifts of $10,000 or more are read. A donor who reaches $1 million
  does it with large cheques, and the cut keeps same-named strangers'
  small gifts out of the total.
* Donors are matched by last name and first name. The file has no donor
  id, so "MUSK, ELON" and "MUSK, ELON REEVE" count as one person, and two
  different people who share a name and both give this much would too.
  A short and a long first name ("CHRIS" and "CHRISTIAN") are joined when
  they share a surname and a ZIP code or city. Other variants ("ANDY" and
  "D ANDREW") stay apart, so a few people appear twice.
* Organisations that a filer reported on an individual's line are dropped.
* Memo lines are skipped (they restate money counted elsewhere), as is the
  conduit's side of an earmarked gift (the recipient reports it as well).
  Refunds are subtracted.

Which way a committee leans:

* a party committee or a candidate's committee: its party;
* anything else: where its own money went, from the FEC's file of
  committee transactions. Spending to support a candidate, and transfers
  or contributions to a committee or candidate, count for that side's
  party. Spending to oppose a candidate counts for the other major party,
  except in a primary, where it says nothing about party. A committee
  leans one way when at least 85% of that money is on one side. Because
  a transfer can go to a committee that is itself classified this way,
  the pass is repeated a few times (a joint fundraising committee that
  feeds a super PAC that runs the adverts);
* otherwise unknown: groups active on both sides, or whose spending is
  not reported to the FEC.
"""

from __future__ import annotations

import csv
import io
import re
import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path

import httpx

from pge.sources.campaigns.ingest import display_name
from pge.sources.fec.bulk import _bulk_url

MIN_GIFT = 10_000  # dollars
MIN_TOTAL = 1_000_000
LEAN_SHARE = 0.85
_TITLES = {"MR", "MRS", "MS", "DR", "JR", "SR", "II", "III", "IV", "HON", "MD", "PHD", "ESQ"}
_CONDUIT_SIDE = {"24T", "24I"}
_KIND = {
    **dict.fromkeys("HSP", "candidate"),
    **dict.fromkeys("XYZ", "party"),
    **dict.fromkeys("OUVW", "super_pac"),
    **dict.fromkeys("NQ", "pac"),
}
FIELDS = [
    "donor_key", "name", "city", "state", "employer", "occupation",
    "cmte_id", "cmte_name", "cmte_kind", "lean", "lean_basis", "amount", "gifts",
]


class RangeFile(io.RawIOBase):
    """A seekable, read-only view of a remote file over HTTP range requests.

    Lets ``zipfile`` open a multi-gigabyte archive and stream one member
    without the archive ever touching the disk.
    """

    def __init__(self, url: str, chunk: int = 32 << 20) -> None:
        self._client = httpx.Client(follow_redirects=True, timeout=120)
        head = self._client.head(url)
        head.raise_for_status()
        self._url = str(head.url)
        self._size = int(head.headers["content-length"])
        self._pos = 0
        self._chunk = chunk
        self._buf = b""
        self._buf_start = 0

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = 0) -> int:
        base = {0: 0, 1: self._pos, 2: self._size}[whence]
        self._pos = base + offset
        return self._pos

    def _fetch(self, start: int, end: int) -> bytes:
        for attempt in range(5):
            try:
                resp = self._client.get(self._url, headers={"Range": f"bytes={start}-{end}"})
                resp.raise_for_status()
                return resp.content
            except httpx.HTTPError:
                if attempt == 4:
                    raise
                time.sleep(2 * (attempt + 1))
        raise AssertionError("unreachable")

    def read(self, n: int = -1) -> bytes:
        if n < 0:
            n = self._size - self._pos
        out = bytearray()
        while n > 0 and self._pos < self._size:
            if not self._buf_start <= self._pos < self._buf_start + len(self._buf):
                end = min(self._size, self._pos + max(self._chunk, n)) - 1
                self._buf = self._fetch(self._pos, end)
                self._buf_start = self._pos
            offset = self._pos - self._buf_start
            piece = self._buf[offset : offset + n]
            out += piece
            self._pos += len(piece)
            n -= len(piece)
        return bytes(out)


def remote_lines(cycle: int) -> Iterator[bytes]:
    """Stream ``itcont.txt`` out of the FEC's individual contributions zip."""
    archive = zipfile.ZipFile(RangeFile(_bulk_url(cycle, "indiv")))
    # The archive also holds the same rows split by date under by_date/.
    member = next(
        i for i in archive.infolist() if i.filename.rsplit("/", 1)[-1] == "itcont.txt"
    )
    with archive.open(member) as src:
        yield from src


def large_gifts(lines: Iterator[bytes]) -> Iterator[list[str]]:
    """Rows for individuals' gifts of ``MIN_GIFT`` or more, memo lines dropped."""
    for line in lines:
        head = line.split(b"|", 15)
        if len(head) < 16 or len(head[14]) < 5 or head[6] != b"IND":
            continue
        try:
            amount = int(head[14])
        except ValueError:
            continue
        if abs(amount) < MIN_GIFT:
            continue
        row = line.decode("latin-1").rstrip("\r\n").split("|")
        if len(row) > 18 and row[18] == "X":
            continue
        if row[5] in _CONDUIT_SIDE:
            continue
        yield row


def donor_key(raw_name: str) -> str:
    """``"MUSK, ELON REEVE MR."`` -> ``"MUSK|ELON"``."""
    last, _, rest = raw_name.upper().replace(".", "").partition(",")
    given = [t for t in rest.replace(",", " ").split() if t not in _TITLES]
    return f"{last.strip()}|{given[0] if given else ''}"


def candidate_parties(cn_zip: Path) -> dict[str, str]:
    """Major-party candidates from the candidate master file."""
    out = {}
    with zipfile.ZipFile(cn_zip) as archive, archive.open(archive.namelist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            p = line.split("|", 3)
            party = {"DEM": "DEM", "DFL": "DEM", "REP": "REP"}.get(p[2].strip()) if len(p) > 2 else None
            if party:
                out[p[0]] = party
    return out


_GAVE = {"24K", "24G", "24C", "24F", "24Z", "24E"}  # money that helps the recipient
_OTHER_SIDE = {"DEM": "REP", "REP": "DEM"}


def committee_leans(
    oth_zip: Path,
    cm: dict[str, dict[str, str]],
    cand_party: dict[str, str],
    rounds: int = 4,
) -> dict[str, str]:
    """Lean of each committee, from where its money went (see module docs)."""
    # filer -> target (committee or candidate id) -> dollars that helped it
    helped: dict[str, Counter[str]] = defaultdict(Counter)
    # filer -> [dollars for Democrats, dollars for Republicans] from attack ads
    attacks: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    with zipfile.ZipFile(oth_zip) as archive, archive.open(archive.namelist()[0]) as f:
        for line in f:
            p = line.split(b"|", 19)
            if len(p) < 19 or p[18] == b"X" or not p[15]:
                continue
            kind = p[5].decode()
            if kind not in _GAVE and kind != "24A":
                continue
            try:
                amount = float(p[14])
            except ValueError:
                continue
            filer, target = p[0].decode(), p[15].decode()
            if kind == "24A":
                side = cand_party.get(target)
                if side and not p[3].startswith(b"P"):
                    attacks[filer][0 if _OTHER_SIDE[side] == "DEM" else 1] += amount
            else:
                helped[filer][target] += amount

    fixed = {
        cmte: info["party"]
        for cmte, info in cm.items()
        if info["kind"] in {"party", "candidate"} and info["party"]
    }
    leans = dict(fixed)
    for _ in range(rounds):
        updated = dict(fixed)
        for filer in helped.keys() | attacks.keys():
            if filer in fixed:
                continue
            dem, rep = attacks.get(filer, (0.0, 0.0))
            for target, amount in helped.get(filer, {}).items():
                side = leans.get(target) if target.startswith("C") else cand_party.get(target)
                if side == "DEM":
                    dem += amount
                elif side == "REP":
                    rep += amount
            total = dem + rep
            if total >= 10_000 and max(dem, rep) / total >= LEAN_SHARE:
                updated[filer] = "DEM" if dem > rep else "REP"
        if updated == leans:
            break
        leans = updated
    return leans


def committees(cm_zip: Path) -> dict[str, dict[str, str]]:
    """Name, kind and stated party of every committee in the master file."""
    out = {}
    with zipfile.ZipFile(cm_zip) as archive, archive.open(archive.namelist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            p = line.rstrip("\n").split("|")
            if len(p) < 15:
                continue
            out[p[0]] = {
                "name": p[1].strip(),
                "kind": _KIND.get(p[9].strip(), "other"),
                "party": {"DEM": "DEM", "DFL": "DEM", "REP": "REP"}.get(p[10].strip(), ""),
            }
    return out


_ORG_WORDS = re.compile(
    r"\b(ASSOCIATION|FUND|LLC|INC|CORP|PAC|COMMITTEE|TRUST|UNION|COMPANY|FOUNDATION|"
    r"PARTNERS|LP|ACCOUNT|FOR|OF|THE)\b"
)


def _is_organisation(raw_name: str) -> bool:
    """A few filers report an organisation's gift on an individual's line."""
    name = raw_name.upper()
    return "," not in name or bool(_ORG_WORDS.search(name))


def _same_person(rows: list[list[str]]) -> dict[str, str]:
    """Keys that are one person under a short and a long first name.

    ``LARSEN|CHRIS`` and ``LARSEN|CHRISTIAN`` are joined when the two share
    a ZIP code or a city: same surname, one first name beginning with the
    other, same place. Returns each key's replacement, the spelling with
    the most money behind it.
    """
    places: dict[str, set[tuple[str, str]]] = defaultdict(set)
    money: Counter[str] = Counter()
    for row in rows:
        key = donor_key(row[7])
        money[key] += abs(int(row[14]))
        state = row[9].strip().upper()
        if row[10].strip():
            places[key].add((state, row[10].strip()[:5]))
        if row[8].strip():
            places[key].add((state, row[8].strip().upper()))
    by_last: dict[str, list[str]] = defaultdict(list)
    for key in money:
        by_last[key.split("|")[0]].append(key)

    parent: dict[str, str] = {}

    def find(k: str) -> str:
        while parent.get(k, k) != k:
            k = parent[k]
        return k

    for keys in by_last.values():
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                fa, fb = a.split("|")[1], b.split("|")[1]
                short, long = sorted((fa, fb), key=len)
                if len(short) >= 3 and long.startswith(short) and places[a] & places[b]:
                    ra, rb = find(a), find(b)
                    if ra != rb:
                        keep, drop = (ra, rb) if money[ra] >= money[rb] else (rb, ra)
                        parent[drop] = keep
                        money[keep] += money[drop]
    return {k: find(k) for k in money if find(k) != k}


def build(
    rows: Iterable[list[str]],
    cm: dict[str, dict[str, str]],
    leans: dict[str, str],
) -> list[dict]:
    """One row per (donor, committee) for donors at ``MIN_TOTAL`` or more."""
    rows = [r for r in rows if not _is_organisation(r[7])]
    same = _same_person(rows)
    totals: Counter[str] = Counter()
    gifts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    seen: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for row in rows:
        key = donor_key(row[7])
        key = same.get(key, key)
        amount = int(row[14])
        if row[5].startswith("2") and row[5].endswith("Y"):
            amount = -abs(amount)  # a refund back to the donor
        totals[key] += amount
        slot = gifts[(key, row[0])]
        slot[0] += amount
        slot[1] += 1
        weight = abs(amount)
        for field, value in (
            ("name", row[7]), ("city", row[8]), ("state", row[9]),
            ("employer", row[11]), ("occupation", row[12]),
        ):
            if value.strip():
                seen[key][field][value.strip()] += weight

    def top(key: str, field: str) -> str:
        counts = seen[key][field]
        return counts.most_common(1)[0][0] if counts else ""

    out = []
    for (key, cmte), (amount, count) in gifts.items():
        if totals[key] < MIN_TOTAL or amount == 0:
            continue
        info = cm.get(cmte, {"name": cmte, "kind": "other", "party": ""})
        lean = leans.get(cmte, "")
        if not lean:
            basis = ""
        elif info["kind"] in {"party", "candidate"} and info["party"]:
            basis = info["kind"]
        else:
            basis = "spending"
        out.append(
            {
                "donor_key": key,
                "name": display_name(top(key, "name")),
                "city": top(key, "city").title(),
                "state": top(key, "state"),
                "employer": top(key, "employer"),
                "occupation": top(key, "occupation"),
                "cmte_id": cmte,
                "cmte_name": info["name"],
                "cmte_kind": info["kind"],
                "lean": lean,
                "lean_basis": basis,
                "amount": amount,
                "gifts": count,
            }
        )
    out.sort(key=lambda r: (-totals[r["donor_key"]], r["donor_key"], -r["amount"]))
    return out


def write_seed(rows: list[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path
