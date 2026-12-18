"""Read senators' financial disclosures from the Senate's eFD site.

The site shows reports only after a visitor acknowledges the legal limits
on their use (5 U.S.C. app. 105(c): no unlawful or commercial use other
than news dissemination, no credit rating, no solicitation). ``open_session``
submits that acknowledgment, as a person does with the checkbox, so only
run this for a use those terms allow.

Electronic reports are web pages with plain tables; paper reports are
scanned images and are recorded as unreadable.
"""

from __future__ import annotations

import html
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import httpx

from pge.sources.disclosures.parse import _money

BASE = "https://efdsearch.senate.gov"
_TRADES, _ANNUAL = 11, 7
_LINK = re.compile(r'href="(/search/view/(ptr|annual|paper)/([0-9a-f-]+)/)"[^>]*>([^<]+)<')
_TABLE = re.compile(r"<table[\s\S]*?</table>")
_ROW = re.compile(r"<tr[^>]*>([\s\S]*?)</tr>")
_CELL = re.compile(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>")
_OWNERS = {"self": "self", "spouse": "spouse", "joint": "joint", "child": "dependent"}
_TX = {"purchase": "purchase", "sale (full)": "sale", "sale (partial)": "partial_sale",
       "exchange": "exchange"}


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


def _iso(text: str) -> str | None:
    try:
        return datetime.strptime(text.strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def _tables(page: str) -> list[tuple[list[str], list[list[str]]]]:
    """Every table as (header texts, rows of raw cell markup)."""
    out = []
    for table in _TABLE.findall(page):
        rows = [_CELL.findall(r) for r in _ROW.findall(table)]
        if rows:
            out.append(([_text(c) for c in rows[0]], rows[1:]))
    return out


def _split_ticker(ticker: str, name: str) -> tuple[str, str]:
    ticker = "" if ticker in ("--", "") else ticker
    lead = re.match(r"^([A-Z][A-Z0-9.]{0,5}) - (.+)$", name)
    if lead:
        return ticker or lead[1], lead[2]
    return ticker, name


def trades(page: str) -> list[dict]:
    """Transactions on a Periodic Transaction Report page."""
    out = []
    for header, rows in _tables(page):
        if "Transaction Date" not in header or "Amount" not in header:
            continue
        col = {name: i for i, name in enumerate(header)}
        for cells in rows:
            if len(cells) < len(header):
                continue
            def get(name: str, cells: list[str] = cells, col: dict[str, int] = col) -> str:
                return _text(cells[col[name]]) if name in col else ""

            tx_date, tx_type = _iso(get("Transaction Date")), _TX.get(get("Type").lower())
            low, high = _money(get("Amount"))
            if not tx_date or not tx_type or low is None:
                continue
            cell = cells[col["Asset Name"]]
            strong = re.search(r"<strong[^>]*>([\s\S]*?)</strong>", cell)
            ticker, name = _split_ticker(get("Ticker"), _text(strong[1]) if strong else _text(cell))
            detail = _text(cell.replace(strong[0], "")) if strong else ""
            comment = " ".join(p for p in (detail, get("Comment")) if p and p != "--")
            out.append(
                {
                    "asset": name, "ticker": ticker, "asset_type": get("Asset Type"),
                    "owner": _OWNERS.get(get("Owner").lower(), "self"), "tx_type": tx_type,
                    "tx_date": tx_date, "notified": tx_date,
                    "amount_min": low, "amount_max": high if high is not None else "",
                    "account": "", "note": comment,
                }
            )
    return out


def holdings(page: str) -> list[dict]:
    """Part 3 (assets) of an annual report page."""
    out = []
    for header, rows in _tables(page):
        if header[1:5] != ["Asset", "Asset Type", "Owner", "Value"]:
            continue
        parents: dict[str, str] = {}
        for cells in rows:
            if len(cells) < 5:
                continue
            number = _text(cells[0])
            strong = re.search(r"<strong[^>]*>([\s\S]*?)</strong>", cells[1])
            ticker, name = _split_ticker("", _text(strong[1] if strong else cells[1]))
            parents[number] = name
            value = _text(cells[4])
            low, high = _money(value)
            if low is None and value in ("--", "", "None"):
                continue  # an account whose contents are listed beneath it
            sub = re.search(r'<div class="muted">([\s\S]*?)</div>', cells[2])
            main = _text(cells[2].split("<div")[0])
            kind = "Real estate" if main == "Real Estate" else (_text(sub[1]) if sub else "") or main
            chain = [parents[number.rsplit(".", n)[0]] for n in range(number.count("."), 0, -1)]
            out.append(
                {
                    "asset": name, "held_in": " › ".join(chain), "ticker": ticker,
                    "asset_type": kind, "owner": _OWNERS.get(_text(cells[3]).lower(), "self"),
                    "value_min": low if low is not None else "",
                    "value_max": high if high is not None else "",
                    "value_note": "" if low is not None else value,
                }
            )
    return out


def senator_index(legislators: list[dict]) -> list[dict]:
    out = []
    for person in legislators:
        if person["terms"][-1]["type"] == "sen":
            name = person["name"]
            firsts = {name.get("first"), name.get("nickname"), name.get("middle")} - {None}
            out.append({"id": f"pol:{person['id']['bioguide']}", "last": _norm(name["last"]),
                        "firsts": {_norm(f) for f in firsts}})
    return out


def match(senators: list[dict], first: str, last: str) -> str | None:
    """The sitting senator a filer row names, if exactly one fits."""
    last = _norm(re.sub(r",.*$", "", last))
    same = [s for s in senators if s["last"] == last] or [
        s for s in senators if last and (last in s["last"] or s["last"] in last)
    ]
    if len(same) > 1:
        tokens = {_norm(t) for t in first.split()}
        same = [s for s in same if any(t and (t in f or f in t) for t in tokens for f in s["firsts"])]
    return same[0]["id"] if len(same) == 1 else None


def open_session() -> httpx.Client:
    """A client that has acknowledged the site's terms of use."""
    client = httpx.Client(
        timeout=90, follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; disclosure-reader)"},
    )
    page = client.get(f"{BASE}/search/home/")
    page.raise_for_status()
    token = re.search(r'csrfmiddlewaretoken" value="([^"]+)"', page.text)
    if not token:
        raise RuntimeError("The Senate site's entry page has changed.")
    client.post(
        f"{BASE}/search/home/",
        data={"prohibition_agreement": "1", "csrfmiddlewaretoken": token[1]},
        headers={"Referer": f"{BASE}/search/home/"},
    ).raise_for_status()
    return client


def search(client: httpx.Client, report_type: int, since: str) -> list[list[str]]:
    """Every sitting-senator report of one type filed since ``since`` (MM/DD/YYYY)."""
    token = client.cookies.get("csrftoken") or ""
    rows: list[list[str]] = []
    while True:
        resp = client.post(
            f"{BASE}/search/report/data/",
            data={
                "start": str(len(rows)), "length": "100", "report_types": json.dumps([report_type]),
                "filer_types": "[1]", "submitted_start_date": f"{since} 00:00:00",
                "submitted_end_date": "", "candidate_state": "", "senator_state": "",
                "office_id": "", "first_name": "", "last_name": "", "csrfmiddlewaretoken": token,
            },
            headers={"Referer": f"{BASE}/search/", "X-CSRFToken": token},
        )
        resp.raise_for_status()
        body = resp.json()
        rows += body["data"]
        if not body["data"] or len(rows) >= int(body["recordsTotal"]):
            return rows


def listed_filings(rows: list[list[str]], kind: str, senators: list[dict]) -> list[dict]:
    """Search rows as filings by sitting senators, superseded versions dropped."""
    latest: dict[tuple, dict] = {}
    for first, last, _, link, filed in rows:
        found, member = _LINK.search(link), match(senators, first, last)
        filed_on = _iso(filed)
        if not found or not member or not filed_on:
            continue
        title = html.unescape(found[4]).strip()
        amended = re.search(r"\(Amendment (\d+)\)", title)
        base = re.sub(r"\s*\(Amendment \d+\)", "", title)
        year = re.search(r"CY (\d{4})", title)
        filing = {
            "doc_id": found[3], "politician_id": member, "kind": kind,
            "year": year[1] if year else filed_on[:4], "filed": filed_on,
            "url": BASE + found[1], "paper": found[2] == "paper",
            "_version": (int(amended[1]) if amended else 0, filed_on),
        }
        # An amendment replaces the report it amends.
        key = (member, base)
        if key not in latest or filing["_version"] > latest[key]["_version"]:
            latest[key] = filing
    return list(latest.values())


def collect(legislators: list[dict], since: str, cache: Path, pause: float = 0.3) -> dict:
    """Filings, trades and latest holdings for sitting senators."""
    cache.mkdir(parents=True, exist_ok=True)
    senators = senator_index(legislators)
    client = open_session()
    filings = listed_filings(search(client, _TRADES, since), "trades", senators)
    annual = listed_filings(search(client, _ANNUAL, since), "annual", senators)
    newest: dict[str, dict] = {}
    for f in annual:
        best = newest.get(f["politician_id"])
        if best is None or (f["year"], f["_version"]) > (best["year"], best["_version"]):
            newest[f["politician_id"]] = f
    filings += newest.values()
    trade_rows, holding_rows = [], []
    for f in filings:
        page = ""
        if not f["paper"]:
            saved = cache / f"{f['doc_id']}.html"
            if not saved.exists():
                resp = client.get(f["url"])
                if resp.status_code == 200 and "Financial Disclosures" in resp.text:
                    saved.write_text(resp.text, encoding="utf-8")
                time.sleep(pause)
            page = saved.read_text(encoding="utf-8") if saved.exists() else ""
        ids = {"doc_id": f["doc_id"], "politician_id": f["politician_id"]}
        if f["kind"] == "trades":
            rows = [{**ids, **r} for r in trades(page)]
            # The site lists only the trade date; the report date is the filing's.
            for r in rows:
                r["notified"] = f["filed"]
            trade_rows += rows
        else:
            rows = [{**ids, "year": f["year"], **r} for r in holdings(page)]
            holding_rows += rows
        f["readable"] = int(bool(page))
        f["items"] = len(rows)
    client.close()
    return {"filings": filings, "trades": trade_rows, "holdings": holding_rows}
