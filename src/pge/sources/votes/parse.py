"""Parse House Clerk and Senate roll-call XML into one common shape."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime

Position = str  # "yea" | "nay" | "present" | "not_voting" | "other"

_POSITIONS: dict[str, Position] = {
    "yea": "yea",
    "aye": "yea",
    "nay": "nay",
    "no": "nay",
    "present": "present",
    "not voting": "not_voting",
}

# House ``legis-num`` prefixes -> conventional citation form.
_HOUSE_MEASURE = re.compile(r"^(H|S) ?(R|J RES|CON RES|RES)? (\d+)$")
_MEASURE_STYLE = {
    ("H", "R"): "H.R.",
    ("H", "J RES"): "H.J.Res.",
    ("H", "CON RES"): "H.Con.Res.",
    ("H", "RES"): "H.Res.",
    ("S", None): "S.",
    ("S", "J RES"): "S.J.Res.",
    ("S", "CON RES"): "S.Con.Res.",
    ("S", "RES"): "S.Res.",
}


@dataclass
class RollCall:
    id: str
    chamber: str  # "house" | "senate"
    congress: int
    session: int
    number: int
    voted_at: str | None  # ISO date
    question: str
    result: str
    category: str  # "legislation" | "nomination" | "procedural"
    measure: str | None  # e.g. "H.R. 1", "S.J.Res. 7", "PN373"
    title: str | None
    yeas: int = 0
    nays: int = 0
    present: int = 0
    not_voting: int = 0
    # (member key, position). The key is a bioguide id for the House and a
    # Senate LIS member id for the Senate.
    votes: list[tuple[str, Position]] = field(default_factory=list)


def roll_call_id(chamber: str, congress: int, session: int, number: int) -> str:
    return f"{chamber[0]}{congress}-{session}-{number}"


def _position(raw: str | None) -> Position:
    return _POSITIONS.get((raw or "").strip().lower(), "other")


def _text(el: ET.Element | None, path: str) -> str:
    if el is None:
        return ""
    return " ".join((el.findtext(path) or "").split())


def _int(raw: str) -> int:
    try:
        return int(raw)
    except ValueError:
        return 0


def _date(raw: str, fmt: str) -> str | None:
    try:
        return datetime.strptime(raw, fmt).date().isoformat()
    except ValueError:
        return None


def house_measure(legis_num: str) -> str | None:
    """``"H CON RES 14"`` -> ``"H.Con.Res. 14"``; None for QUORUM, JOURNAL etc."""
    m = _HOUSE_MEASURE.match(" ".join(legis_num.upper().split()))
    if not m:
        return None
    style = _MEASURE_STYLE.get((m.group(1), m.group(2)))
    return f"{style} {m.group(3)}" if style else None


def is_house_roll_call(xml: bytes) -> bool:
    """The Clerk answers a missing roll number with an HTML page and a 200."""
    return b"<rollcall-vote" in xml[:2000]


def parse_house(xml: bytes) -> RollCall:
    root = ET.fromstring(xml)
    meta = root.find("vote-metadata")
    congress = _int(_text(meta, "congress"))
    session = _int(_text(meta, "session")[:1])
    number = _int(_text(meta, "rollcall-num"))
    voted_at = _date(_text(meta, "action-date"), "%d-%b-%Y")
    measure = house_measure(_text(meta, "legis-num"))
    totals = meta.find("vote-totals/totals-by-vote") if meta is not None else None
    rc = RollCall(
        id=roll_call_id("house", congress, session, number),
        chamber="house",
        congress=congress,
        session=session,
        number=number,
        voted_at=voted_at,
        question=_text(meta, "vote-question"),
        result=_text(meta, "vote-result"),
        category="legislation" if measure else "procedural",
        measure=measure,
        title=_text(meta, "vote-desc") or None,
        yeas=_int(_text(totals, "yea-total")),
        nays=_int(_text(totals, "nay-total")),
        present=_int(_text(totals, "present-total")),
        not_voting=_int(_text(totals, "not-voting-total")),
    )
    for rv in root.iterfind("vote-data/recorded-vote"):
        leg = rv.find("legislator")
        bioguide = leg.get("name-id") if leg is not None else None
        if bioguide:
            rc.votes.append((bioguide, _position(rv.findtext("vote"))))
    return rc


def parse_senate(xml: bytes) -> RollCall:
    root = ET.fromstring(xml)
    congress = _int(_text(root, "congress"))
    session = _int(_text(root, "session"))
    number = _int(_text(root, "vote_number"))
    # "March 3, 2025,  06:27 PM" -> keep the date part only.
    voted_at = _date(",".join(_text(root, "vote_date").split(",")[:2]), "%B %d, %Y")

    doc_name = _text(root, "document/document_name")
    doc_type = _text(root, "document/document_type")
    amended = _text(root, "amendment/amendment_to_document_number")
    if doc_type.upper().startswith("PN"):
        category, measure = "nomination", doc_name or doc_type
    elif doc_name or amended:
        category, measure = "legislation", doc_name or amended
    else:
        category, measure = "procedural", None

    title = (
        _text(root, "document/document_title")
        or _text(root, "vote_document_text")
        or _text(root, "vote_title")
    )
    rc = RollCall(
        id=roll_call_id("senate", congress, session, number),
        chamber="senate",
        congress=congress,
        session=session,
        number=number,
        voted_at=voted_at,
        question=_text(root, "vote_question_text") or _text(root, "question"),
        result=_text(root, "vote_result"),
        category=category,
        measure=measure,
        title=title or None,
        yeas=_int(_text(root, "count/yeas")),
        nays=_int(_text(root, "count/nays")),
        present=_int(_text(root, "count/present")),
        not_voting=_int(_text(root, "count/absent")),
    )
    for member in root.iterfind("members/member"):
        lis = (member.findtext("lis_member_id") or "").strip()
        if lis:
            rc.votes.append((lis, _position(member.findtext("vote_cast"))))
    return rc


def parse_senate_menu(xml: bytes) -> list[int]:
    """Vote numbers listed in a session's ``vote_menu`` file, ascending."""
    root = ET.fromstring(xml)
    return sorted(
        _int(v.findtext("vote_number") or "") for v in root.iterfind("votes/vote")
    )
