import os, sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(os.getenv("DATABASE_PATH", "data/sevavoice.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

@contextmanager
def connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with connection() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS bookings (
          id INTEGER PRIMARY KEY AUTOINCREMENT, patient_name TEXT NOT NULL,
          service TEXT NOT NULL, appointment_date TEXT NOT NULL, slot TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'CONFIRMED', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS handoffs (
          id INTEGER PRIMARY KEY AUTOINCREMENT, reason TEXT NOT NULL, summary TEXT NOT NULL,
          priority TEXT NOT NULL DEFAULT 'NORMAL', status TEXT NOT NULL DEFAULT 'PENDING',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL,
          detail TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)

def log_event(event_type: str, detail: str):
    with connection() as c:
        c.execute("INSERT INTO events(event_type, detail) VALUES (?, ?)", (event_type, detail))

def available_slots(date: str):
    slots = ["09:00 AM", "10:00 AM", "11:30 AM", "02:00 PM", "04:30 PM", "06:00 PM"]
    with connection() as c:
        taken = {r[0] for r in c.execute("SELECT slot FROM bookings WHERE appointment_date=? AND status='CONFIRMED'", (date,))}
    return [s for s in slots if s not in taken]

def create_booking(patient_name: str, service: str, date: str, slot: str):
    slots = available_slots(date)
    if slot not in slots:
        return {"success": False, "message": "That slot is no longer available. Please choose one of the currently available slots.", "available_slots": slots}
    with connection() as c:
        cur = c.execute("INSERT INTO bookings(patient_name, service, appointment_date, slot) VALUES (?, ?, ?, ?)", (patient_name, service, date, slot))
        booking_id = cur.lastrowid
    log_event("APPOINTMENT_BOOKED", f"Booking #{booking_id}: {patient_name} | {service} | {date} | {slot}")
    return {"success": True, "booking_id": booking_id, "patient_name": patient_name, "service": service, "date": date, "slot": slot, "message": "Appointment confirmed in the demo booking system."}

def create_handoff(reason: str, summary: str, priority: str = "NORMAL"):
    priority = priority.upper() if priority.upper() in {"NORMAL", "HIGH", "URGENT"} else "NORMAL"
    with connection() as c:
        cur = c.execute("INSERT INTO handoffs(reason, summary, priority) VALUES (?, ?, ?)", (reason, summary, priority))
        hid = cur.lastrowid
    log_event("HUMAN_HANDOFF", f"Handoff #{hid} [{priority}]: {reason} — {summary}")
    return {"success": True, "handoff_id": hid, "priority": priority, "message": "A receptionist handoff has been created."}

def rows(query, params=()):
    with connection() as c:
        return [dict(r) for r in c.execute(query, params).fetchall()]
