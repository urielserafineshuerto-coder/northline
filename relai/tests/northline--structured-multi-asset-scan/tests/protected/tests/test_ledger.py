"""Audit ledger tests: append, verify, tamper detection."""

from northline.ledger import Ledger, verify_dict


def test_append_and_verify(tmp_path):
    ledger = Ledger(tmp_path / "test.db")
    ledger.append("init", {"paper_only": True})
    ledger.append("trade", {"pnl": "1.00"})
    result = ledger.verify()
    assert result.ok is True
    assert result.entries == 2
    assert verify_dict(result)["ok"] is True
    ledger.close()


def test_malformed_payload_reported_as_corruption(tmp_path):
    ledger = Ledger(tmp_path / "bad.db")
    ledger.append("init", {"paper_only": True})
    ledger.close()
    import sqlite3

    conn = sqlite3.connect(str(tmp_path / "bad.db"))
    conn.execute("UPDATE entries SET payload = 'not-json' WHERE seq = 1")
    conn.commit()
    conn.close()
    ledger = Ledger(tmp_path / "bad.db")
    result = ledger.verify()
    assert result.ok is False
    assert "Invalid payload JSON" in result.error
    ledger.close()


def test_tamper_detected(tmp_path):
    ledger = Ledger(tmp_path / "test.db")
    ledger.append("init", {"paper_only": True})
    ledger.close()
    # Tamper: rewrite the payload directly in SQLite.
    import sqlite3

    conn = sqlite3.connect(str(tmp_path / "test.db"))
    conn.execute("UPDATE entries SET payload = '{\"paper_only\": false}' WHERE seq = 1")
    conn.commit()
    conn.close()
    ledger2 = Ledger(tmp_path / "test.db")
    result = ledger2.verify()
    assert result.ok is False
    ledger2.close()
