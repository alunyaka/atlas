"""Small, disposable cache of per-file parser results, outside the Git tree.

Only JSON metadata is stored. SQL, imports and calls are resolved against the
current revision, never against a cached project graph. Missing, busy or
damaged storage falls back to parsing the authorized source in memory.
"""
from contextlib import suppress
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import zlib


MAX_BYTES = 64 * 1024**2
MAX_RECORD = 4 * 1024**2
BATCH = 128


def parse(graph, family, path, text, parser):
    """Support collectors both inside a scan and on standalone graphs."""
    cache = getattr(graph, "parsed", None)
    if cache is None:
        return parser(text, path)
    return cache.read(family, path, text, parser)


class BlobCache:
    def __init__(self, path, repo, version, queue, stats=None):
        self.db = None
        self.pending = 0
        self.ids = {}
        self.stats = stats if stats is not None else {}
        for key in ("hits", "misses", "writes"):
            self.stats.setdefault(key, 0)
        if path is None:
            return
        self.version = (version, sys.implementation.cache_tag, 1)
        try:
            path = Path(path)
            if path.is_symlink() or path.resolve().is_relative_to(repo):
                return
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not path.exists():
                path.touch(mode=0o600, exist_ok=False)
            if not path.is_file():
                return
            self.db = db = sqlite3.connect(path, timeout=0.1)
            db.execute("PRAGMA trusted_schema=OFF")
            pages = MAX_BYTES // db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={pages}")
            self.capacity = pages
            db.execute("CREATE TABLE IF NOT EXISTS facts (key BLOB UNIQUE, data BLOB NOT NULL)")
            self.ids = {name: oid for name, _, oid in queue}
        except (OSError, RuntimeError, sqlite3.Error):
            self._close()

    def __enter__(self):
        return self

    def _close(self):
        if self.db is not None:
            with suppress(sqlite3.Error):
                self.db.close()
            self.db = None

    def __exit__(self, *_):
        if self.db is not None:
            with suppress(sqlite3.Error):
                self.db.commit()
            self._close()

    def _trim(self):
        # Reuse free pages. Reads never write bookkeeping rows or require a lock
        # on other readers. Evict old insertions only when space runs low.
        used = self.db.execute("PRAGMA page_count").fetchone()[0]
        used -= self.db.execute("PRAGMA freelist_count").fetchone()[0]
        if used > self.capacity * 0.85:
            self.db.execute(
                "DELETE FROM facts WHERE rowid IN (SELECT rowid FROM facts ORDER BY rowid "
                "LIMIT (SELECT 1+count(*)/4 FROM facts))"
            )

    def read(self, family, path, text, parser):
        if self.db is None:
            return parser(text, path)
        # Worktree inputs have no Git object ID. Use their decoded content,
        # never a timestamp, branch name or index entry from another version.
        oid = self.ids.get(path) or sha256(text.encode()).hexdigest()
        key = sha256(json.dumps([self.version, family, path, oid]).encode()).digest()
        try:
            row = self.db.execute("SELECT data FROM facts WHERE key=?", (key,)).fetchone()
            if row:
                check, packed = row[0][:32], row[0][32:]
                if sha256(key + packed).digest() == check:
                    decoder = zlib.decompressobj()
                    data = decoder.decompress(packed, MAX_RECORD + 1)
                    if decoder.eof and len(data) <= MAX_RECORD:
                        result = json.loads(data)
                        self.stats["hits"] += 1
                        return result
        except (ValueError, TypeError, RecursionError, zlib.error):
            pass
        except sqlite3.Error:
            self._close()
        self.stats["misses"] += 1
        result = parser(text, path)
        if self.db is not None:
            try:
                raw = json.dumps(result, separators=(",", ":"), allow_nan=False).encode()
                if len(raw) <= MAX_RECORD:
                    if not self.pending:
                        self._trim()
                    packed = zlib.compress(raw, 1)
                    self.db.execute("INSERT OR REPLACE INTO facts VALUES (?,?)",
                                    (key, sha256(key + packed).digest() + packed))
                    self.stats["writes"] += 1
                    self.pending += 1
                    if self.pending >= BATCH:
                        self.db.commit()
                        self.pending = 0
            except (ValueError, TypeError, RecursionError, sqlite3.Error):
                self._close()
        return result
