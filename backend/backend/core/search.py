"""Rebuildable local substring index. Nothing is written outside the history."""
import sqlite3
import threading
from collections.abc import Callable


class TranscriptIndex:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        self._trigrams = False
        self._versions: dict[str, str] = {}

    def _connect(self) -> sqlite3.Connection:
        if self._db is None:
            db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
            db.execute("PRAGMA temp_store=MEMORY")
            try:
                db.execute(
                    "CREATE VIRTUAL TABLE texts USING fts5(id UNINDEXED, body, "
                    "tokenize='trigram case_sensitive 1')"
                )
                self._trigrams = True
            except sqlite3.OperationalError:
                # Some Python distributions ship SQLite without FTS5.
                db.execute("CREATE TABLE texts(id TEXT PRIMARY KEY, body TEXT)")
            self._db = db
        return self._db

    def matches(
        self, versions: dict[str, str], query: str, read_text: Callable[[str], str],
    ) -> set[str]:
        # Only searches wait on indexing. The cross-process history lock is released
        # before any transcript is opened. Reconcile changes by the API or CLI.
        with self._lock:
            db = self._connect()
            for item_id, version in list(self._versions.items()):
                if versions.get(item_id) != version:
                    db.execute("DELETE FROM texts WHERE id=?", (item_id,))
                    del self._versions[item_id]
            for item_id, version in versions.items():
                if item_id in self._versions:
                    continue
                try:
                    body = read_text(item_id).casefold()
                except (OSError, UnicodeError):
                    continue
                db.execute("INSERT INTO texts VALUES (?, ?)", (item_id, body))
                self._versions[item_id] = version

            if not query:  # Prepare the index once the first page has been sent.
                return set()
            if self._trigrams and len(query) >= 3 and "\x00" not in query:
                # A literal phrase preserves punctuation, accents and partial words.
                phrase = '"' + query.replace('"', '""') + '"'
                rows = db.execute("SELECT id FROM texts WHERE body MATCH ?", (phrase,))
            else:
                rows = db.execute("SELECT id FROM texts WHERE instr(body, ?) > 0", (query,))
            return {row[0] for row in rows}
