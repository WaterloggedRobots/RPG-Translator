"""Translation memory shared by every game.

Lines are stored by their exact source text, so the same line in another game
(menu terms, common phrases, a sequel's recurring names) is never sent to a
translator twice. Hand-edited lines are stored under the ``manual`` backend and
win over machine translations.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

MANUAL = "manual"


class TranslationMemory:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS tm ("
                " backend TEXT NOT NULL, src TEXT NOT NULL, tl TEXT NOT NULL,"
                " created REAL NOT NULL, PRIMARY KEY (backend, src))")
            self._db.commit()

    def get(self, src: str, backend: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT tl FROM tm WHERE src = ? AND backend IN (?, ?)"
                " ORDER BY backend = ? DESC LIMIT 1",
                (src, MANUAL, backend, MANUAL)).fetchone()
        return row[0] if row else None

    def get_many(self, srcs: list[str], backend: str) -> dict[str, str]:
        out: dict[str, str] = {}
        with self._lock:
            for i in range(0, len(srcs), 500):
                chunk = srcs[i:i + 500]
                marks = ",".join("?" * len(chunk))
                rows = self._db.execute(
                    f"SELECT src, tl, backend FROM tm WHERE backend IN (?, ?)"
                    f" AND src IN ({marks})", (MANUAL, backend, *chunk)).fetchall()
                for src, tl, b in rows:
                    if b == MANUAL or src not in out:
                        out[src] = tl
        return out

    def put(self, src: str, tl: str, backend: str) -> None:
        self.put_many({src: tl}, backend)

    def put_many(self, pairs: dict[str, str], backend: str) -> None:
        now = time.time()
        with self._lock:
            self._db.executemany(
                "INSERT OR REPLACE INTO tm (backend, src, tl, created) VALUES (?, ?, ?, ?)",
                [(backend, s, t, now) for s, t in pairs.items()])
            self._db.commit()

    def delete_backend(self, backend: str) -> int:
        with self._lock:
            n = self._db.execute("DELETE FROM tm WHERE backend = ?", (backend,)).rowcount
            self._db.commit()
        return n

    def stats(self) -> list[tuple[str, int]]:
        with self._lock:
            return self._db.execute(
                "SELECT backend, COUNT(*) FROM tm GROUP BY backend ORDER BY 2 DESC").fetchall()

    def dump(self, backend: str | None = None) -> list[tuple[str, str, str]]:
        with self._lock:
            if backend:
                return self._db.execute(
                    "SELECT backend, src, tl FROM tm WHERE backend = ?", (backend,)).fetchall()
            return self._db.execute("SELECT backend, src, tl FROM tm").fetchall()

    def close(self) -> None:
        with self._lock:
            self._db.close()
