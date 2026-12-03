from pathlib import Path
import re

KNOWLEDGE_PATH = Path(__file__).resolve().parent.parent / "data" / "clinic_knowledge.md"

def retrieve(query: str, limit: int = 3):
    text = KNOWLEDGE_PATH.read_text(encoding="utf-8")
    chunks = [x.strip() for x in re.split(r"\n(?=##? )", text) if x.strip()]
    terms = {w.lower() for w in re.findall(r"[\w₹]+", query) if len(w) > 2}
    scored = []
    for chunk in chunks:
        words = set(w.lower() for w in re.findall(r"[\w₹]+", chunk))
        score = len(terms & words)
        if score:
            scored.append((score, chunk))
    scored.sort(key=lambda x: x[0], reverse=True)
    return "\n\n".join(c for _, c in scored[:limit]) or "No exact knowledge-base match. Do not guess; ask a receptionist."
