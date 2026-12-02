"""Sensor database package for sensor IC/module recommendation.

Provides search across ~1,500 sensor ICs and modules with:
- FTS5 full-text search (name, description, manufacturer)
- Parametric filters (measure, type, protocol, platform)
- Ranked by platform support count

The database is built from scraped JSON data on first use, and again when an existing file
lacks columns the search reads (one built by an older version).
"""

import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from ..db_worker import serialized
from .connection import build_sensor_database
from .search import search_sensors

logger = logging.getLogger(__name__)

__all__ = [
    "SensorDatabase",
    "get_sensor_db",
    "close_sensor_db",
]

# Database paths - configurable via environment variables
_PACKAGE_DATA_DIR = Path(__file__).parent.parent.parent.parent / "data"
DEFAULT_DATA_DIR = Path(os.environ.get("SENSOR_DATA_DIR", str(_PACKAGE_DATA_DIR)))
DEFAULT_DB_PATH = Path(os.environ.get("SENSOR_DB_PATH", str(DEFAULT_DATA_DIR / "sensor.db")))


# Columns the search reads that older builds lack (0.10.17: lifecycle_status, successor). The image
# builds its database fresh; a checkout run from source keeps data/sensor.db between versions.
REQUIRED_COLUMNS = frozenset({"lifecycle_status", "successor"})

# After a failed build (on Windows another process holding sensor.db stops the swap) calls fail at
# once for this long instead of each rebuilding for a second or two and failing the same way
BUILD_RETRY_SECONDS = 300


def _has_required_columns(db_path: Path) -> bool:
    """Whether the file's sensors table has REQUIRED_COLUMNS: False for an older build or a file that
    isn't a sensor database; True while another process holds it locked (rebuilding wouldn't help)."""
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(sensors)")}
    except sqlite3.OperationalError as e:
        return "locked" in str(e)
    except sqlite3.Error:
        return False
    return REQUIRED_COLUMNS <= columns


class SensorDatabase:
    """SQLite database for sensor IC/module recommendation.

    Thread safety: One connection, serialized by a reentrant lock for the full
    operation, initialization and close. Runtime queries are read-only; WAL is
    configured at initialization, after the optional build of a missing database.
    """

    def __init__(self, db_path: Path | None = None, data_dir: Path | None = None,
                 clock: Callable[[], float] = time.monotonic):
        """clock: times BUILD_RETRY_SECONDS after a failed build; tests pass a fake."""
        self.db_path = db_path or DEFAULT_DB_PATH
        self.data_dir = data_dir or DEFAULT_DATA_DIR
        self._conn: sqlite3.Connection | None = None
        self._conn_lock = threading.RLock()
        self._clock = clock
        self._build_failed: tuple[float, Exception] | None = None

    @serialized
    def _ensure_db(self) -> None:
        """Ensure database exists, build if missing or outdated. Thread-safe."""
        if self._conn is not None:
            return

        with self._conn_lock:
            # Double-check after acquiring lock
            if self._conn is not None:
                return

            if not self.db_path.exists():
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                logger.info(f"Sensor database not found at {self.db_path}, building...")
                self._build()
            elif not _has_required_columns(self.db_path):
                # build() writes a temp file and swaps it in: the old one is replaced whole
                logger.warning(f"Sensor database at {self.db_path} was built by an older version, rebuilding...")
                self._build()

            self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA query_only=ON")

    def _build(self) -> None:
        """Build the database; within BUILD_RETRY_SECONDS of a failed build, fail at once."""
        if self._build_failed is not None:
            failed_at, error = self._build_failed
            wait = BUILD_RETRY_SECONDS - (self._clock() - failed_at)
            if wait > 0:
                raise RuntimeError(f"Sensor database build failed; next try in {wait:.0f} s: {error}") from error
        try:
            build_sensor_database(self.data_dir, self.db_path)
        except Exception as error:
            self._build_failed = (self._clock(), error)
            raise
        self._build_failed = None

    @serialized
    def close(self) -> None:
        """Close database connection. Thread-safe."""
        with self._conn_lock:
            if self._conn:
                self._conn.close()
                self._conn = None

    @serialized
    def search(
        self,
        query: str | None = None,
        measure: str | list[str] | None = None,
        type: str | None = None,
        protocol: str | None = None,
        platform: str | None = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        """Search sensors with FTS5 + parametric filters.

        Args:
            query: Free-text search (name, description, manufacturer)
            measure: What to measure (single or list for AND)
            type: Sensing technology filter
            protocol: Interface protocol filter
            platform: Platform support filter
            limit: Max results (default 15)

        Returns:
            {"total": N, "results": [...]}
        """
        self._ensure_db()
        if not self._conn:
            return {"error": "Sensor database not available", "results": [], "total": 0}

        return search_sensors(
            conn=self._conn,
            query=query,
            measure=measure,
            type=type,
            protocol=protocol,
            platform=platform,
            limit=limit,
        )

    @serialized
    def get_stats(self) -> dict[str, Any]:
        """Get database statistics."""
        self._ensure_db()
        if not self._conn:
            return {"error": "Sensor database not available"}

        total = self._conn.execute("SELECT COUNT(*) FROM sensors").fetchone()[0]

        platforms = {
            row[0]: row[1]
            for row in self._conn.execute(
                "SELECT platform, COUNT(*) FROM sensor_platforms GROUP BY platform ORDER BY 2 DESC"
            )
        }

        measures = {
            row[0]: row[1]
            for row in self._conn.execute(
                "SELECT measure, COUNT(*) FROM sensor_measures GROUP BY measure ORDER BY 2 DESC LIMIT 20"
            )
        }

        return {
            "total_sensors": total,
            "platforms": platforms,
            "top_measures": measures,
        }


# Global singleton with thread safety
_db: SensorDatabase | None = None
_db_lock = threading.Lock()


def get_sensor_db() -> SensorDatabase:
    """Get or create the global sensor database instance (thread-safe)."""
    global _db
    if _db is None:
        with _db_lock:
            if _db is None:
                _db = SensorDatabase()
    return _db


def close_sensor_db() -> None:
    """Close the global sensor database instance (thread-safe)."""
    global _db
    with _db_lock:
        if _db:
            _db.close()
            _db = None
