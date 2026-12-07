from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

APP_ID = "clipboard-keeper"
DATA_DIR = Path.home() / ".local/share" / APP_ID
CONFIG_DIR = Path.home() / ".config" / APP_ID
DB_PATH = DATA_DIR / "history.db"
SETTINGS_PATH = CONFIG_DIR / "settings.json"

DEFAULTS = {
    "hotkey": "<Ctrl><Alt>space",
    "max_items": 250,
    "paste_delay_ms": 70,
    "autostart": True,
    "ignore_whitespace": True,
    "paused": False,
    "max_text_chars": 200_000,
}


def load_settings() -> dict[str, Any]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if SETTINGS_PATH.exists():
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            merged = dict(DEFAULTS)
            merged.update({k: v for k, v in data.items() if k in DEFAULTS})
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    return dict(DEFAULTS)


def save_settings(settings: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class Store:
    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init()

    def _init(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                text TEXT,
                image BLOB,
                preview TEXT,
                width INTEGER,
                height INTEGER,
                pinned INTEGER DEFAULT 0,
                created_at REAL,
                used_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_items_order
                ON items(pinned DESC, used_at DESC);
            """
        )
        self.conn.commit()

    def add_text(self, text: str, max_items: int) -> Optional[int]:
        now = time.time()
        existing = self.conn.execute(
            "SELECT id, pinned FROM items WHERE kind='text' AND text=? LIMIT 1",
            (text,),
        ).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE items SET used_at=?, preview=? WHERE id=?",
                (now, _preview_text(text), existing["id"]),
            )
            self.conn.commit()
            return int(existing["id"])
        cur = self.conn.execute(
            """
            INSERT INTO items(kind, text, preview, pinned, created_at, used_at)
            VALUES('text', ?, ?, 0, ?, ?)
            """,
            (text, _preview_text(text), now, now),
        )
        self.conn.commit()
        self._trim(max_items)
        return int(cur.lastrowid)

    def add_image(
        self, blob: bytes, width: int, height: int, max_items: int
    ) -> Optional[int]:
        now = time.time()
        existing = self.conn.execute(
            "SELECT id FROM items WHERE kind='image' AND image=? LIMIT 1",
            (blob,),
        ).fetchone()
        preview = f"صورة {width}×{height}"
        if existing:
            self.conn.execute(
                "UPDATE items SET used_at=?, preview=?, width=?, height=? WHERE id=?",
                (now, preview, width, height, existing["id"]),
            )
            self.conn.commit()
            return int(existing["id"])
        cur = self.conn.execute(
            """
            INSERT INTO items(kind, image, preview, width, height, pinned, created_at, used_at)
            VALUES('image', ?, ?, ?, ?, 0, ?, ?)
            """,
            (blob, preview, width, height, now, now),
        )
        self.conn.commit()
        self._trim(max_items)
        return int(cur.lastrowid)

    def _trim(self, max_items: int) -> None:
        row = self.conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()
        extra = int(row["c"]) - int(max_items)
        if extra <= 0:
            return
        self.conn.execute(
            """
            DELETE FROM items WHERE id IN (
                SELECT id FROM items WHERE pinned=0
                ORDER BY used_at ASC LIMIT ?
            )
            """,
            (extra,),
        )
        self.conn.commit()

    def list_items(self, query: str = "", limit: int = 250) -> list[sqlite3.Row]:
        q = query.strip()
        if q:
            like = f"%{q}%"
            return list(
                self.conn.execute(
                    """
                    SELECT * FROM items
                    WHERE preview LIKE ? OR IFNULL(text,'') LIKE ?
                    ORDER BY pinned DESC, used_at DESC
                    LIMIT ?
                    """,
                    (like, like, limit),
                )
            )
        return list(
            self.conn.execute(
                """
                SELECT * FROM items
                ORDER BY pinned DESC, used_at DESC
                LIMIT ?
                """,
                (limit,),
            )
        )

    def get(self, item_id: int) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM items WHERE id=?", (item_id,)
        ).fetchone()

    def touch(self, item_id: int) -> None:
        self.conn.execute(
            "UPDATE items SET used_at=? WHERE id=?", (time.time(), item_id)
        )
        self.conn.commit()

    def toggle_pin(self, item_id: int) -> None:
        self.conn.execute(
            "UPDATE items SET pinned = 1 - pinned WHERE id=?", (item_id,)
        )
        self.conn.commit()

    def delete(self, item_id: int) -> None:
        self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
        self.conn.commit()

    def clear_unpinned(self) -> None:
        self.conn.execute("DELETE FROM items WHERE pinned=0")
        self.conn.commit()

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])


def _preview_text(text: str, limit: int = 140) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"
