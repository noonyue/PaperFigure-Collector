"""Versioned SQLite cache. Pending/failure results are never cached."""

from __future__ import annotations
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
from contextlib import closing


class TranslationCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS translations (key TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )

    @staticmethod
    def key(original, target, glossary, model):
        return sha256(
            json.dumps(
                [original, target, glossary, model],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

    def get(self, key):
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute(
                "SELECT payload FROM translations WHERE key=?", (key,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO translations(key,payload) VALUES (?,?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )
