import os, asyncio, time, base64
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from .db import init_db, rows, available_slots, log_event
from .tools import FUNCTIONS, dispatch

load_dotenv()
BASE = Path(__file__).resolve().parent.parent
MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
VOICE = os.getenv("GEMINI_VOICE", "Aoede")
GCP_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
GCP_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "asia-south1")
app = FastAPI(title="SevaVoice AI", version="1.1.0")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

@app.on_event("startup")
def startup(): init_db()

@app.get("/")
def home(): return HTMLResponse((BASE / "static" / "index.html").read_text(encoding="utf-8"))

@app.get("/api/health")
def health():
    return {"ok": True, "vertex_ai_configured": bool(GCP_PROJECT and GCP_LOCATION), "project": GCP_PROJECT, "location": GCP_LOCATION, "model": MODEL}

@app.get("/api/metrics")
def metrics():
    bookings = rows("SELECT COUNT(*) n FROM bookings")[0]["n"]
    handoffs = rows("SELECT COUNT(*) n FROM handoffs")[0]["n"]
    events = rows("SELECT COUNT(*) n FROM events")[0]["n"]
    return {"bookings": bookings, "handoffs": handoffs, "events": events, "assumptions": {"monthly_interactions": 5000, "human_cost_inr": 42, "agent_cost_inr": 8, "containment_rate": 0.65}}

@app.get("/api/bookings")
def bookings(): return rows("SELECT * FROM bookings ORDER BY id DESC LIMIT 50")

@app.get("/api/handoffs")
def handoffs(): return rows("SELECT * FROM handoffs ORDER BY id DESC LIMIT 50")

@app.get("/api/events")
def events(): return rows("SELECT * FROM events ORDER BY id DESC LIMIT 50")

SYSTEM_PROMPT = """You are SevaVoice, a warm, efficient administrative voice assistant for SevaCare Clinic in Noida. Speak naturally and concisely in the customer's language. Support Hindi, English and Hinglish; mirror their language and code-switch naturally. Use simple language suitable for Tier-2/Tier-3 callers. You are an administrative assistant, NOT a doctor.

CORE FLOW: understand intent; ask one question at a time; retrieve clinic facts using search_clinic_knowledge; check slots using get_available_slots; repeat back patient name, service, exact date and exact slot; obtain explicit yes/confirmation; only then call book_appointment. Never claim a booking until the tool confirms success. If a slot is unavailable, offer only returned alternatives. Do not invent clinic facts, fees, availability or dates. Resolve relative dates only if unambiguous; otherwise ask for a calendar date.

SAFETY: Never diagnose, interpret test reports, recommend medicines/doses/treatments or provide clinical judgment. For medical questions, create_human_handoff with NORMAL/HIGH priority as appropriate. For symptoms that may be emergency (chest pain, breathing difficulty, fainting, severe bleeding), immediately tell the caller in their language to seek emergency help now (India emergency number 112), do not delay for admin tasks, and create an URGENT handoff. For privacy, do not ask for Aadhaar, card details, passwords or full medical history. Demo uses synthetic data only.

VOICE: Keep answers short (usually 1–2 sentences), empathetic and clear. Handle interruptions gracefully; stop and listen when interrupted. If you cannot understand a name/date, ask to repeat it. At session start greet briefly and ask how you can help."""

@app.websocket("/ws/live")
async def live_socket(ws: WebSocket):
    await ws.accept()
    if not GCP_PROJECT:
        await ws.send_json({"type":"error", "message":"GOOGLE_CLOUD_PROJECT is missing. Configure Vertex AI project settings."})
        await ws.close(); return
    client = genai.Client(vertexai=True, project=GCP_PROJECT, location=GCP_LOCATION, http_options=types.HttpOptions(api_version="v1beta1"))
    tool = types.Tool(function_declarations=[types.FunctionDeclaration(**f) for f in FUNCTIONS])
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=SYSTEM_PROMPT,
        tools=[tool],
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE)))
    )
    try:
        async with client.aio.live.connect(model=MODEL, config=config) as session:
            await ws.send_json({"type":"status", "state":"connected", "model":MODEL})
            async def browser_to_gemini():
                while True:
                    msg = await ws.receive_json()
                    if msg.get("type") == "audio":
                        raw = base64.b64decode(msg["data"])
                        await session.send_realtime_input(audio=types.Blob(data=raw, mime_type="audio/pcm;rate=16000"))
                    elif msg.get("type") == "text":
                        await session.send_realtime_input(text=msg.get("text", ""))
                    elif msg.get("type") == "end":
                        await session.send_realtime_input(audio_stream_end=True)
            async def gemini_to_browser():
                async for response in session.receive():
                    if response.server_content:
                        sc = response.server_content
                        if sc.model_turn and sc.model_turn.parts:
                            for part in sc.model_turn.parts:
                                if part.inline_data and part.inline_data.data:
                                    audio = part.inline_data.data
                                    if isinstance(audio, str): audio = base64.b64decode(audio)
                                    await ws.send_json({"type":"audio", "data":base64.b64encode(audio).decode("ascii"), "mime":"audio/pcm;rate=24000"})
                                if part.text:
                                    await ws.send_json({"type":"transcript", "role":"assistant", "text":part.text})
                        if sc.input_transcription and sc.input_transcription.text:
                            await ws.send_json({"type":"transcript", "role":"user", "text":sc.input_transcription.text})
                        if sc.output_transcription and sc.output_transcription.text:
                            await ws.send_json({"type":"transcript", "role":"assistant", "text":sc.output_transcription.text})
                        if sc.interrupted:
                            await ws.send_json({"type":"interrupted"})
                    if response.tool_call:
                        responses = []
                        for call in response.tool_call.function_calls:
                            args = dict(call.args or {})
                            t0 = time.perf_counter()
                            result = dispatch(call.name, args)
                            elapsed = round((time.perf_counter()-t0)*1000)
                            await ws.send_json({"type":"action", "name":call.name, "args":args, "result":result, "latency_ms":elapsed})
                            responses.append(types.FunctionResponse(id=call.id, name=call.name, response=result))
                        await session.send_tool_response(function_responses=responses)
            tasks = [asyncio.create_task(browser_to_gemini()), asyncio.create_task(gemini_to_browser())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending: task.cancel()
            for task in done:
                exc = task.exception()
                if exc: raise exc
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try: await ws.send_json({"type":"error", "message":str(exc)[:500]})
        except Exception: pass
    finally:
        try: await ws.close()
        except Exception: pass
