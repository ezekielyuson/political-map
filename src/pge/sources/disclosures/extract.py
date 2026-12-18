"""Build the disclosure seed files from the House Clerk's public filings.

``pge extract disclosures`` downloads the Clerk's yearly index of filings,
keeps those by sitting House members, reads each report (see ``parse``)
and writes three small files under ``seeds/disclosures``: the filings,
the trades and the latest year-end holdings. The site build only loads
those files. Needs the ``pdftotext`` program (poppler-utils).

Senators' reports come from the Senate's own site (see ``senate``).
"""

from __future__ import annotations

import csv
import io
import re
import subprocess
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx
import yaml

from pge.sources.disclosures import parse, senate

BASE = "https://disclosures-clerk.house.gov/public_disc"
SEEDS = Path("seeds/disclosures")
FILING_FIELDS = ["doc_id", "politician_id", "kind", "year", "filed", "url", "readable", "items"]
TRADE_FIELDS = [
    "doc_id", "politician_id", "owner", "asset", "ticker", "asset_type", "tx_type", "tx_date",
    "notified", "amount_min", "amount_max", "account", "note",
]
HOLDING_FIELDS = [
    "doc_id", "politician_id", "year", "owner", "asset", "held_in", "ticker", "asset_type",
    "value_min", "value_max", "value_note",
]
_KINDS = {"P": "trades", "O": "annual"}


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


def member_index(legislators: list[dict], since: str = "2025-01-01") -> list[dict]:
    """Sitting members who have served in the House since ``since``, with
    every (state, district) they held. Includes those now in the Senate."""
    out = []
    for person in legislators:
        seats = {
            (t["state"], int(t.get("district") or 0))
            for t in person["terms"]
            if t["type"] == "rep" and t["end"] >= since
        }
        if seats:
            out.append(
                {"id": f"pol:{person['id']['bioguide']}", "last": _norm(person["name"]["last"]),
                 "seats": seats, "states": {state for state, _ in seats}}
            )
    return out


def _match(members: list[dict], state: str, district: int, last: str, sitting: bool) -> str | None:
    """The member a filing belongs to. The seat and surname must agree; a
    filing marked "Hon." may instead match the only member of that surname
    in the state, since the index sometimes lists an old district."""
    same_name = [m for m in members if last in m["last"] or m["last"] in last]
    for m in same_name:
        if (state, district) in m["seats"]:
            return m["id"]
    in_state = [m for m in same_name if state in m["states"]]
    return in_state[0]["id"] if sitting and len(in_state) == 1 else None


def filings_for_members(index_text: str, members: list[dict]) -> list[dict]:
    """Rows of the Clerk's index that are trade or annual reports by members."""
    out = []
    for row in csv.DictReader(io.StringIO(index_text), delimiter="\t"):
        kind = _KINDS.get((row.get("FilingType") or "").strip())
        code = (row.get("StateDst") or "").strip()
        doc_id = (row.get("DocID") or "").strip()
        last = _norm(row.get("Last") or "")
        if not kind or len(code) != 4 or not code[2:].isdigit() or not doc_id.isdigit() or not last:
            continue
        sitting = (row.get("Prefix") or "").strip().startswith("Hon")
        # The seat's filings include candidates'; keep the member's own.
        member = _match(members, code[:2], int(code[2:]), last, sitting)
        if not member:
            continue
        year = (row.get("Year") or "").strip()
        folder = "ptr-pdfs" if kind == "trades" else "financial-pdfs"
        out.append(
            {
                "doc_id": doc_id, "politician_id": member, "kind": kind, "year": year,
                "filed": datetime.strptime(row["FilingDate"].strip(), "%m/%d/%Y").date().isoformat(),
                "url": f"{BASE}/{folder}/{year}/{doc_id}.pdf",
            }
        )
    return out


def fetch_index(client: httpx.Client, year: int) -> str:
    resp = client.get(f"{BASE}/financial-pdfs/{year}FD.zip")
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        return z.read(f"{year}FD.txt").decode("utf-8-sig")


def pdf_text(client: httpx.Client, url: str, cache: Path) -> str:
    """The report's text; empty for a scanned paper filing or a failed download."""
    pdf = cache / url.rsplit("/", 1)[-1]
    if not pdf.exists():
        try:
            resp = client.get(url)
            resp.raise_for_status()
        except httpx.HTTPError:
            return ""
        pdf.write_bytes(resp.content)
    done = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], capture_output=True, timeout=120, check=False
    )
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def build(legislators_yaml: Path, years: list[int], cache: Path, seeds: Path = SEEDS) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    with legislators_yaml.open(encoding="utf-8") as f:
        legislators = yaml.safe_load(f)
    members = member_index(legislators)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; disclosure-reader)"}
    with httpx.Client(timeout=90, follow_redirects=True, headers=headers) as client:
        filings = [f for y in years for f in filings_for_members(fetch_index(client, y), members)]
        # Holdings come from each member's most recent annual report only.
        latest: dict[str, dict] = {}
        for f in filings:
            if f["kind"] == "annual":
                best = latest.get(f["politician_id"])
                if best is None or (f["year"], f["filed"]) > (best["year"], best["filed"]):
                    latest[f["politician_id"]] = f
        wanted = [f for f in filings if f["kind"] == "trades" or latest[f["politician_id"]] is f]
        with ThreadPoolExecutor(max_workers=4) as pool:
            texts = list(pool.map(lambda f: pdf_text(client, f["url"], cache), wanted))
    trades, holdings = [], []
    for filing, text in zip(wanted, texts, strict=True):
        ids = {"doc_id": filing["doc_id"], "politician_id": filing["politician_id"]}
        if filing["kind"] == "trades":
            rows = [{**ids, **r} for r in parse.trades(text)]
            trades += rows
        else:
            rows = [
                {**ids, "year": filing["year"], **r}
                for r in parse.holdings(text)
                if r["value_note"] != "None"  # sold during the year
            ]
            holdings += rows
        filing["readable"] = int(bool(text.strip()))
        filing["items"] = len(rows)
    upper = senate.collect(legislators, f"01/01/{min(years)}", cache / "senate")
    wanted += upper["filings"]
    trades += upper["trades"]
    holdings += upper["holdings"]
    wanted.sort(key=lambda f: (f["filed"], f["doc_id"]))
    trades.sort(key=lambda r: (r["tx_date"], r["doc_id"], r["asset"]))
    holdings.sort(key=lambda r: (r["politician_id"], r["asset"]))
    _write(seeds / "filings.csv", FILING_FIELDS, wanted)
    _write(seeds / "trades.csv", TRADE_FIELDS, trades)
    _write(seeds / "holdings.csv", HOLDING_FIELDS, holdings)
    return {
        "filings": len(wanted), "unreadable": sum(not f["readable"] for f in wanted),
        "trades": len(trades), "holdings": len(holdings),
        "members": len({f["politician_id"] for f in wanted}),
    }
