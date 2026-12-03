from datetime import datetime, timedelta, timezone

from .db import available_slots, create_booking, create_handoff
from .knowledge import retrieve

IST = timezone(timedelta(hours=5, minutes=30))


def check_date(value):
    """Return an error dict if `value` is not a real, non-past YYYY-MM-DD date, else None."""
    try:
        day = datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        return {"success": False, "error": "Date must be a real calendar date in YYYY-MM-DD format. Ask the caller to confirm the date."}
    if day < datetime.now(IST).date():
        return {"success": False, "error": "That date is in the past. Ask the caller for a future date."}
    return None

FUNCTIONS = [
    {"name": "search_clinic_knowledge", "description": "Retrieve grounded clinic policy, services, fees, location or hours from the clinic knowledge base. Use this before answering factual clinic questions.", "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING", "description": "Customer's question or topic"}}, "required": ["query"]}},
    {"name": "get_available_slots", "description": "Check current demo appointment availability for a date. Date must be YYYY-MM-DD. Only offer returned slots.", "parameters": {"type": "OBJECT", "properties": {"date": {"type": "STRING", "description": "Appointment date YYYY-MM-DD"}}, "required": ["date"]}},
    {"name": "book_appointment", "description": "Create a confirmed appointment in SQLite. Call ONLY after the customer explicitly confirms the exact patient name, service, date and slot. Never infer consent.", "parameters": {"type": "OBJECT", "properties": {"patient_name": {"type": "STRING"}, "service": {"type": "STRING"}, "date": {"type": "STRING", "description": "YYYY-MM-DD"}, "slot": {"type": "STRING", "description": "Exact slot string returned by get_available_slots"}}, "required": ["patient_name", "service", "date", "slot"]}},
    {"name": "create_human_handoff", "description": "Create a receptionist or clinician handoff for medical advice, emergencies, sensitive complaints, uncertainty or a request for a human.", "parameters": {"type": "OBJECT", "properties": {"reason": {"type": "STRING"}, "summary": {"type": "STRING"}, "priority": {"type": "STRING", "enum": ["NORMAL", "HIGH", "URGENT"]}}, "required": ["reason", "summary", "priority"]}}
]

def dispatch(name, args):
    if name == "search_clinic_knowledge": return {"knowledge": retrieve(args.get("query", ""))}
    if name == "get_available_slots":
        return check_date(args.get("date")) or {"date": args["date"], "available_slots": available_slots(args["date"])}
    if name == "book_appointment":
        missing = [k for k in ("patient_name", "service", "date", "slot") if not args.get(k)]
        if missing: return {"success": False, "error": f"Missing: {', '.join(missing)}. Ask the caller for it."}
        return check_date(args["date"]) or create_booking(args["patient_name"], args["service"], args["date"], args["slot"])
    if name == "create_human_handoff":
        return create_handoff(args.get("reason", "Unspecified"), args.get("summary", ""), args.get("priority", "NORMAL"))
    return {"success": False, "error": "Unknown function"}
