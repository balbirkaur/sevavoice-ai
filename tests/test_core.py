from app.db import init_db, available_slots, create_booking, create_handoff, rows
from app.knowledge import retrieve

def test_knowledge_retrieval():
    result = retrieve("clinic opening hours and location")
    assert "SevaCare" in result

def test_booking_and_handoff(tmp_path, monkeypatch):
    from app import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    init_db()
    assert "09:00 AM" in available_slots("2026-12-04")
    booking = create_booking("Demo Patient", "CBC", "2026-12-04", "09:00 AM")
    assert booking["success"] is True
    assert "09:00 AM" not in available_slots("2026-12-04")
    handoff = create_handoff("Medical advice", "Asked for medicine", "HIGH")
    assert handoff["success"] is True
    assert rows("SELECT COUNT(*) n FROM handoffs")[0]["n"] == 1


def test_tool_date_validation(tmp_path, monkeypatch):
    from app import db
    from app.tools import dispatch
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    init_db()
    assert dispatch("get_available_slots", {"date": "tomorrow"})["success"] is False
    assert dispatch("get_available_slots", {"date": "2001-01-01"})["success"] is False
    assert dispatch("book_appointment", {"patient_name": "A", "service": "CBC", "date": "2099-01-05"})["success"] is False
    assert dispatch("get_available_slots", {"date": "2099-01-05"})["available_slots"]
