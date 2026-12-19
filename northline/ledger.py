"""Tamper-evident audit ledger: append-only SHA-256 hash-chained SQLite."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class LedgerVerifyResult:
    ok: bool
    entries: int
    error: str = ""


def _canonical(event: dict[str, Any]) -> str:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), default=str)


def _entry_hash(prev_hash: str, event: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(event)).encode()).hexdigest()


class Ledger:
    def __init__(self, db_path: str | Path = "northline_ledger.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS entries ("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "ts TEXT NOT NULL, kind TEXT NOT NULL, "
            "payload TEXT NOT NULL, prev_hash TEXT NOT NULL, "
            "hash TEXT NOT NULL)"
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def _last_hash(self) -> str:
        row = self._conn.execute(
            "SELECT hash FROM entries ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else GENESIS_HASH

    def append(self, kind: str, payload: dict[str, Any]) -> str:
        event = {
            "kind": kind,
            "payload": payload,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        prev = self._last_hash()
        digest = _entry_hash(prev, event)
        self._conn.execute(
            "INSERT INTO entries (ts, kind, payload, prev_hash, hash) "
            "VALUES (?, ?, ?, ?, ?)",
            (event["ts"], kind, json.dumps(payload, sort_keys=True, default=str), prev, digest),
        )
        self._conn.commit()
        return digest

    def verify(self) -> LedgerVerifyResult:
        rows = self._conn.execute(
            "SELECT seq, ts, kind, payload, prev_hash, hash FROM entries ORDER BY seq"
        ).fetchall()
        prev = GENESIS_HASH
        for seq, ts, kind, payload_json, prev_hash, digest in rows:
            if prev_hash != prev:
                return LedgerVerifyResult(ok=False, entries=len(rows), error=f"Chain break at seq {seq}")
            try:
                payload = json.loads(payload_json)
            except (TypeError, json.JSONDecodeError):
                return LedgerVerifyResult(ok=False, entries=len(rows), error=f"Invalid payload JSON at seq {seq}")
            event = {"kind": kind, "payload": payload, "ts": ts}
            if _entry_hash(prev, event) != digest:
                return LedgerVerifyResult(ok=False, entries=len(rows), error=f"Hash mismatch at seq {seq}")
            prev = digest
        return LedgerVerifyResult(ok=True, entries=len(rows))

    def reset(self) -> None:
        self._conn.execute("DELETE FROM entries")
        self._conn.commit()

    def export(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT seq, ts, kind, payload, prev_hash, hash FROM entries ORDER BY seq"
        ).fetchall()
        return [
            {"seq": s, "ts": t, "kind": k, "payload": json.loads(p), "prev_hash": ph, "hash": h}
            for s, t, k, p, ph, h in rows
        ]


def verify_dict(result: LedgerVerifyResult) -> dict[str, Any]:
    """Serialize without __dict__ (slots-safe per AGENTS.md §3)."""
    return asdict(result)
