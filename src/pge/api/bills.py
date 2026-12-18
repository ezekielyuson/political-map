"""Attach what a bill does to the votes taken on it."""

import re

from pge.graph.db import GraphDB

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def blurb(summary: str | None, limit: int = 320) -> str | None:
    """The opening of a summary: whole sentences, up to about ``limit`` characters."""
    if not summary:
        return None
    first, *rest = (part.strip() for part in summary.split("\n\n"))
    if not first.endswith((".", "!", "?")) and rest:
        # The opening runs into a list ("programs that address" + items).
        items = []
        for item in rest:
            if len(first) + sum(len(i) + 2 for i in items) + len(item) > limit:
                break
            items.append(item.rstrip(";,. ").removesuffix(" and").rstrip(";, "))
        if not items:
            return first.rstrip(":, ") + "…"
        more = "" if len(items) == len(rest) else "; and more"
        return f"{first.rstrip(': ')}: {'; '.join(items)}{more}."
    out = ""
    for sentence in _SENTENCE.split(first):
        if out and len(out) + len(sentence) > limit:
            break
        out = f"{out} {sentence}".strip()
    return out if len(out) <= limit * 2 else out[:limit].rsplit(" ", 1)[0] + "…"


def _has_bills(db: GraphDB) -> bool:
    return (
        db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'bills'"
        ).fetchone()
        is not None
    )


def get(db: GraphDB, congress: int, measure: str | None) -> dict | None:
    """Everything stored about one bill."""
    if not measure or not _has_bills(db):
        return None
    row = db.conn.execute(
        "SELECT * FROM bills WHERE congress = ? AND measure = ?", (congress, measure)
    ).fetchone()
    return dict(row) if row else None


def describe(db: GraphDB, rows: list[dict]) -> list[dict]:
    """Add ``description``, ``policy_area`` and the sponsor to each row that
    has a ``congress`` and ``measure``; ``None`` where nothing is known."""
    keys = {(r["congress"], r["measure"]) for r in rows if r.get("measure")}
    found: dict[tuple[int, str], dict] = {}
    if keys and _has_bills(db):
        for congress in {k[0] for k in keys}:
            measures = [m for c, m in keys if c == congress]
            marks = ", ".join("?" * len(measures))
            for b in db.conn.execute(
                "SELECT congress, measure, summary, policy_area, sponsor_id, sponsor_name, "
                f"sponsor_party, sponsor_state FROM bills WHERE congress = ? AND measure IN ({marks})",
                (congress, *measures),
            ):
                found[(b["congress"], b["measure"])] = dict(b)
    for r in rows:
        b = found.get((r.get("congress"), r.get("measure")), {})
        r["description"] = blurb(b.get("summary"))
        for field in ("policy_area", "sponsor_id", "sponsor_name", "sponsor_party",
                      "sponsor_state"):
            r[field] = b.get(field)
    return rows
