from .db import available_slots, create_booking, create_handoff
from .knowledge import retrieve

FUNCTIONS = [
    {"name": "search_clinic_knowledge", "description": "Retrieve grounded clinic policy, services, fees, location or hours from the clinic knowledge base. Use this before answering factual clinic questions.", "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING", "description": "Customer's question or topic"}}, "required": ["query"]}},
    {"name": "get_available_slots", "description": "Check current demo appointment availability for a date. Date must be YYYY-MM-DD. Only offer returned slots.", "parameters": {"type": "OBJECT", "properties": {"date": {"type": "STRING", "description": "Appointment date YYYY-MM-DD"}}, "required": ["date"]}},
    {"name": "book_appointment", "description": "Create a confirmed appointment in SQLite. Call ONLY after the customer explicitly confirms the exact patient name, service, date and slot. Never infer consent.", "parameters": {"type": "OBJECT", "properties": {"patient_name": {"type": "STRING"}, "service": {"type": "STRING"}, "date": {"type": "STRING", "description": "YYYY-MM-DD"}, "slot": {"type": "STRING", "description": "Exact slot string returned by get_available_slots"}}, "required": ["patient_name", "service", "date", "slot"]}},
    {"name": "create_human_handoff", "description": "Create a receptionist or clinician handoff for medical advice, emergencies, sensitive complaints, uncertainty or a request for a human.", "parameters": {"type": "OBJECT", "properties": {"reason": {"type": "STRING"}, "summary": {"type": "STRING"}, "priority": {"type": "STRING", "enum": ["NORMAL", "HIGH", "URGENT"]}}, "required": ["reason", "summary", "priority"]}}
]

def dispatch(name, args):
    if name == "search_clinic_knowledge": return {"knowledge": retrieve(args.get("query", ""))}
    if name == "get_available_slots": return {"date": args["date"], "available_slots": available_slots(args["date"])}
    if name == "book_appointment": return create_booking(args["patient_name"], args["service"], args["date"], args["slot"])
    if name == "create_human_handoff": return create_handoff(args["reason"], args["summary"], args["priority"])
    return {"success": False, "error": "Unknown function"}
