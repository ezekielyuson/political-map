"""Build the database that ships with the hosted API.

Runs during the Vercel build. Every source is public and needs no key.
Members of Congress are required; each later step is allowed to fail so
one unreachable source does not take the whole site down. The result is
reported at the end and exposed at ``/health``.
"""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB = DATA / "pge.db"


def pge(*args: str) -> bool:
    cmd = [sys.executable, "-c", "from pge.cli import app; app()", *args, "--path", str(DB)]
    print(f"[build] pge {' '.join(args)}", flush=True)
    return subprocess.run(cmd, cwd=ROOT, env=_env()).returncode == 0


def _env() -> dict[str, str]:
    import os

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def main() -> int:
    if DATA.exists():
        shutil.rmtree(DATA)
    DATA.mkdir(parents=True)
    ref = str(DATA / "ref")
    votes = str(DATA / "votes")

    if not pge("db", "init"):
        return 1
    if not pge("ingest", "congress", "--entity", "bootstrap", "--legislators-cache", ref):
        return 1

    this_year = date.today().year
    # A Congress runs two calendar years, starting in the odd one.
    first_year = this_year if this_year % 2 == 1 else this_year - 1
    cycle = first_year - 1  # most recent finished election cycle

    steps = {
        "donations": lambda: pge("ingest", "fec", "--entity", "bulk-pas2", "--cycle", str(cycle)),
        # The last finished cycle and the one under way.
        "campaigns": lambda: all(
            pge("ingest", "campaigns", "--cycle", str(c), "--legislators-cache", ref)
            for c in (cycle, cycle + 2)
        ),
        # People who gave $1 million or more, from the extracts in seeds/donors.
        "donors": lambda: all(
            pge("ingest", "donors", "--cycle", str(c)) for c in (cycle, cycle + 2)
        ),
        # How people at large companies give; after donors, which it links to.
        "companies": lambda: all(
            pge("ingest", "companies", "--cycle", str(c)) for c in (cycle, cycle + 2)
        ),
        "votes": lambda: all(
            pge("ingest", "votes", "--year", str(y), "--legislators-cache", ref, "--cache", votes)
            for y in range(first_year, this_year + 1)
        ),
        # What each voted-on bill does; needs the votes above.
        "bills": lambda: pge("ingest", "bills", "--cache", str(DATA / "bills")),
        # Which members the major outlets have named (file kept by the news scan).
        "news": lambda: pge("ingest", "news"),
        # Trades and holdings members reported to the House Clerk (seed files).
        "disclosures": lambda: pge("ingest", "disclosures"),
        "officials": lambda: pge("ingest", "officials", "--cache", str(DATA / "openstates")),
        "elections": lambda: pge("ingest", "elections", "--cache", str(DATA / "elections")),
    }
    failed = [name for name, run in steps.items() if not run()]

    # Leave one plain file: no journal beside it, nothing but the database.
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.close()
    for path in DATA.iterdir():
        if path != DB:
            shutil.rmtree(path) if path.is_dir() else path.unlink()

    print(f"[build] database: {DB.stat().st_size / 1e6:.1f} MB", flush=True)
    if failed:
        print(f"[build] WARNING: steps failed and were skipped: {', '.join(failed)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
