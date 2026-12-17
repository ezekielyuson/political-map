"""Entry point for the hosted API (Vercel).

The database is built once at deploy time by ``scripts/vercel_build.py``
and shipped beside this file; the function's filesystem is read-only, so
the API opens it read-only.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

os.environ.setdefault("PGE_DB_PATH", str(ROOT / "data" / "pge.db"))
os.environ.setdefault("PGE_DB_READONLY", "1")

from pge.api.app import create_app  # noqa: E402

app = create_app()
