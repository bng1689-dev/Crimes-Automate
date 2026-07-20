"""pytest bootstrap: isolate data dirs + put backend on the import path.

config.py reads CRIMES_DATA_DIR / CRIMES_UPLOAD_DIR / CRIMES_DB_PATH at import
time and importing `server` runs db.init_db() — so these env vars must be set
to a throwaway temp location BEFORE any backend module is imported, to avoid
touching the real ~/.crimes data during tests.
"""
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="crimes_test_"))
os.environ.setdefault("CRIMES_DATA_DIR", str(_TMP / "data"))
os.environ.setdefault("CRIMES_UPLOAD_DIR", str(_TMP / "uploads"))
os.environ.setdefault("CRIMES_DB_PATH", str(_TMP / "data" / "test.db"))

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "app" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
