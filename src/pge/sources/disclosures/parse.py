"""Read the text of House financial disclosure PDFs.

Two kinds of report are read, both as laid-out text from ``pdftotext
-layout``: Periodic Transaction Reports (trades, due within 45 days) and
the Schedule A of annual reports (assets held at year end). Values are
reported in ranges, never exact amounts. Reports filed on paper are
scanned images with no text and yield nothing.
"""

from __future__ import annotations

import re
from datetime import date, datetime

OWNERS = {"SP": "spouse", "JT": "joint", "DC": "dependent"}
_META = re.compile(r"^\s*([A-Z])(?:\s+([A-Z]))?\s*:\s*(.*)$")
_MONEY = re.compile(r"\$[\d,]+")
_TRADE = re.compile(
    r"^\s*(?:(?P<owner>SP|JT|DC)\s+)?(?P<asset>\S.*?)\s+(?P<type>P|S \(partial\)|S|E)\s+"
    r"(?P<tx>\d\d/\d\d/\d{4})\s+(?P<notified>\d\d/\d\d/\d{4})\s+(?P<amount>.*)$"
)
_HOLDING = re.compile(
    r"^(?P<asset>\S.*?)(?:\s+(?P<owner>SP|JT|DC)\s+|\s{2,})"
    r"(?P<value>\$[\d,]+\s*-(?:\s*\$[\d,]+)?|Over\s+\$[\d,]+|None|Undetermined|Spouse/DC Over.*?)"
    r"(?:\s{1,}.*)?$"
)
_TICKER = re.compile(r"\(([A-Z][A-Z0-9.]{0,5})\)")
_TYPE = re.compile(r"\[([A-Z0-9]{2})\]")
_TRADE_TYPES = {"P": "purchase", "S": "sale", "S (partial)": "partial_sale", "E": "exchange"}


def _money(text: str) -> tuple[int | None, int | None]:
    """("$1,001 - $15,000") -> (1001, 15000); "Over $50,000,000" -> (50000000, None)."""
    found = [int(m.replace("$", "").replace(",", "")) for m in _MONEY.findall(text)]
    if not found:
        return None, None
    if len(found) == 1:
        # "Over $50,000,000" has no upper bound; a lone figure is an exact amount.
        return found[0], None if "over" in text.lower() else found[0]
    return found[0], found[1]


def _date(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%m/%d/%Y").date()
    except ValueError:
        return None


def _asset(text: str) -> dict:
    """Split "Account ⇒ Asset (TICK) [ST]" into its parts."""
    text = " ".join(text.split())
    kind = _TYPE.search(text)
    *holders, name = [part.strip() for part in _TYPE.sub("", text).split("⇒")]
    ticker = _TICKER.findall(name)
    return {
        "asset": name or (holders.pop() if holders else ""),
        "held_in": " › ".join(holders),
        "ticker": ticker[-1] if ticker else "",
        "asset_type": kind.group(1) if kind else "",
    }


def _is_header(line: str) -> bool:
    s = line.strip()
    return s.startswith(("ID ", "Asset ", "Type ", "Gains >", "$200?", "$1,000?", "Date "))


def trades(text: str) -> list[dict]:
    """Transactions in a Periodic Transaction Report."""
    out: list[dict] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = _TRADE.match(lines[i])
        i += 1
        if not m or _is_header(lines[i - 1]):
            continue
        asset, amount, account, note = m["asset"], m["amount"], "", ""
        in_meta = in_note = False
        while i < len(lines) and not _TRADE.match(lines[i]):
            line = lines[i]
            if line.startswith("* For the complete list") or line.strip().startswith("I CERTIFY"):
                break
            i += 1
            if not line.strip():
                in_note = False
                continue
            if _is_header(line):
                continue
            meta = _META.match(line)
            if meta:
                in_meta = True
                in_note = meta[1] == "D" and not meta[2]
                if meta[1] == "S" and meta[2] == "O":
                    account = meta[3].strip()
                elif in_note:
                    note = meta[3].strip()
                continue
            if in_meta:
                if in_note:  # a description that runs onto the next line
                    note += " " + line.strip()
                continue
            money = _MONEY.findall(line)
            if money:
                amount += " " + " ".join(money)
            left = _MONEY.sub("", line).strip()
            if left:
                asset += " " + re.split(r"\s{3,}", left)[0]
        low, high = _money(amount)
        tx = _date(m["tx"])
        if tx is None or low is None:
            continue
        parts = _asset(asset)
        held_in = parts.pop("held_in")
        out.append(
            {
                **parts,
                "owner": OWNERS.get(m["owner"] or "", "self"),
                "tx_type": _TRADE_TYPES[m["type"]],
                "tx_date": tx.isoformat(),
                "notified": (_date(m["notified"]) or tx).isoformat(),
                "amount_min": low, "amount_max": high if high is not None else "",
                "account": account or held_in, "note": note,
            }
        )
    return out


def holdings(text: str) -> list[dict]:
    """Assets listed in Schedule A of an annual report."""
    out: list[dict] = []
    active = False
    current: dict | None = None
    asset_open = False

    def close() -> None:
        nonlocal current
        if current:
            low, high = _money(current.pop("_value"))
            out.append(
                {
                    **_asset(current.pop("_asset")), **current,
                    "value_min": low if low is not None else "",
                    "value_max": high if high is not None else "",
                }
            )
        current = None

    for line in text.splitlines():
        stripped = line.strip()
        if "Value of Asset" in line:
            active = True
            continue
        # Schedule B onwards (transactions, earned income, liabilities ...).
        if active and (re.match(r"^S\s+[B-J]\s*:", stripped) or "Tx. Type" in line):
            break
        if not active or not stripped or _is_header(line):
            # A name that ends in the account arrow carries on after a page break.
            if not stripped and not (current and current["_asset"].rstrip().endswith("⇒")):
                asset_open = False
            continue
        if _META.match(line):
            asset_open = False
            continue
        m = _HOLDING.match(line)
        if m:
            close()
            value = m["value"]
            current = {
                "_asset": m["asset"], "_value": value,
                "owner": OWNERS.get(m["owner"] or "", "self"),
                "value_note": value if not _MONEY.search(value) else "",
            }
            asset_open = True
            continue
        if current is None:
            continue
        money = _MONEY.findall(line)
        if money and current["_value"].rstrip().endswith("-"):
            current["_value"] += " " + money[0]
        if asset_open and not line.startswith(" "):
            current["_asset"] += " " + re.split(r"\s{2,}", stripped)[0]
    close()
    return out
