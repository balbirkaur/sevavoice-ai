
import os
import asyncio
import time
import base64
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent

# Must run BEFORE importing .db / .tools: db.py reads DATABASE_PATH at import time.
load_dotenv(BASE / ".env")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

from .db import init_db, rows  # noqa: E402
from .tools import FUNCTIONS, dispatch  # noqa: E402

log = logging.getLogger("sevavoice")

IST = timezone(timedelta(hours=5, minutes=30))

MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live")
VOICE = os.getenv("GEMINI_VOICE", "Aoede")
GCP_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")
# gemini-3.8-live on Vertex AI is served from us-central1 (and the us / eu multi-regions).
# asia-south1 is NOT supported for it, even if your Cloud Run service runs there.
GCP_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
LIVE_LOCATIONS = {"us-central1", "us", "eu"}


def location_warning():
    if MODEL.startswith("gemini-3.8-live") and GCP_LOCATION not in LIVE_LOCATIONS:
        return (
            f"{MODEL} is not served from '{GCP_LOCATION}' on Vertex AI. "
            "Set GOOGLE_CLOUD_LOCATION=us-central1."
        )
    return None

app = FastAPI(title="SevaVoice AI", version="1.1.0")

app.mount(
    "/static",
    StaticFiles(directory=BASE / "static"),
    name="static"
)


@app.on_event("startup")
def startup():
    init_db()
    if location_warning():
        log.warning(location_warning())


@app.get("/")
def home():
    return HTMLResponse(
        (BASE / "static" / "index.html").read_text(encoding="utf-8")
    )


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "vertex_ai_configured": bool(GCP_PROJECT and GCP_LOCATION),
        "project": GCP_PROJECT,
        "location": GCP_LOCATION,
        "model": MODEL,
        "warning": location_warning()
    }


@app.get("/api/metrics")
def metrics():
    bookings = rows("SELECT COUNT(*) n FROM bookings")[0]["n"]
    handoffs = rows("SELECT COUNT(*) n FROM handoffs")[0]["n"]
    events = rows("SELECT COUNT(*) n FROM events")[0]["n"]

    return {
        "bookings": bookings,
        "handoffs": handoffs,
        "events": events,
        "assumptions": {
            "monthly_interactions": 5000,
            "human_cost_inr": 42,
            "agent_cost_inr": 8,
            "containment_rate": 0.65
        }
    }


@app.get("/api/bookings")
def bookings():
    return rows("SELECT * FROM bookings ORDER BY id DESC LIMIT 50")


@app.get("/api/handoffs")
def handoffs():
    return rows("SELECT * FROM handoffs ORDER BY id DESC LIMIT 50")


@app.get("/api/events")
def events():
    return rows("SELECT * FROM events ORDER BY id DESC LIMIT 50")


SYSTEM_PROMPT = """You are SevaVoice, a warm, efficient administrative voice assistant for SevaCare Clinic in Noida.

Speak naturally and concisely in the customer's language.
Support Hindi, English and Hinglish.
Mirror their language and code-switch naturally.
Use simple language suitable for Tier-2/Tier-3 callers.

You are an administrative assistant, NOT a doctor.

CORE FLOW:
1. Understand the customer's intent.
2. Ask one question at a time.
3. Retrieve clinic facts using search_clinic_knowledge.
4. Check slots using get_available_slots.
5. Repeat back patient name, service, exact date and exact slot.
6. Obtain explicit yes/confirmation.
7. Only then call book_appointment.
8. Wait for the tool result before confirming the booking to the customer.

Never claim a booking until the tool confirms success.

If a slot is unavailable, offer only returned alternatives.
Do not invent clinic facts, fees, availability or dates.
Resolve relative dates only if unambiguous; otherwise ask for a calendar date.

SAFETY:
Never diagnose, interpret test reports, recommend medicines/doses/treatments or provide clinical judgment.

For medical questions, create_human_handoff with NORMAL/HIGH priority as appropriate.

For symptoms that may be emergency (chest pain, breathing difficulty, fainting, severe bleeding), immediately tell the caller in their language to seek emergency help now (India emergency number 112), do not delay for admin tasks, and create an URGENT handoff.

For privacy, do not ask for Aadhaar, card details, passwords or full medical history.
Demo uses synthetic data only.

VOICE:
Keep answers short (usually 1–2 sentences), empathetic and clear.
Handle interruptions gracefully; stop and listen when interrupted.
If you cannot understand a name/date, ask to repeat it.
At session start greet briefly and ask how you can help.
"""


def build_system_prompt():
    now = datetime.now(IST)
    return SYSTEM_PROMPT + (
        f"\nCURRENT DATE: {now:%A, %d %B %Y} IST (today = {now:%Y-%m-%d}).\n"
        "Use this to resolve 'aaj', 'kal', 'parso', 'tomorrow' and weekday names. "
        "Always convert to YYYY-MM-DD for tools, and say the full date aloud when confirming.\n"
    )


@app.websocket("/ws/live")
async def live_socket(ws: WebSocket):

    await ws.accept()

    if not GCP_PROJECT:
        await ws.send_json({
            "type": "error",
            "message": "GOOGLE_CLOUD_PROJECT is missing. Configure Vertex AI project settings."
        })
        await ws.close()
        return

    client = genai.Client(
        vertexai=True,
        project=GCP_PROJECT,
        location=GCP_LOCATION,
        http_options=types.HttpOptions(api_version="v1beta1")
    )

    # gemini-3.8-live defaults to NON_BLOCKING tools: the model keeps talking while a tool
    # runs. This app needs the opposite (never confirm a booking before the tool returns).
    tool = types.Tool(
        function_declarations=[
            types.FunctionDeclaration(**f, behavior=types.Behavior.BLOCKING)
            for f in FUNCTIONS
        ]
    )

    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=build_system_prompt(),
        tools=[tool],
        # Transcripts only exist if you ask for them (audio-only replies have no part.text).
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=VOICE
                )
            )
        )
    )

    try:

        async with client.aio.live.connect(
            model=MODEL,
            config=config
        ) as session:

            await ws.send_json({
                "type": "status",
                "state": "connected",
                "model": MODEL
            })

            try:
                await session.send_client_content(
                    turns=types.Content(
                        role="user",
                        parts=[types.Part(text=(
                            "Session started. Greet the caller briefly in Hinglish "
                            "and ask how you can help."
                        ))]
                    ),
                    turn_complete=True
                )
            except Exception:
                log.exception("Could not send greeting kick-off")

            async def browser_to_gemini():

                while True:

                    msg = await ws.receive_json()

                    if msg.get("type") == "audio":

                        raw = base64.b64decode(msg["data"])

                        await session.send_realtime_input(
                            audio=types.Blob(
                                data=raw,
                                mime_type="audio/pcm;rate=16000"
                            )
                        )

                    elif msg.get("type") == "text":

                        await session.send_realtime_input(
                            text=msg.get("text", "")
                        )

                    elif msg.get("type") == "end":

                        await session.send_realtime_input(
                            audio_stream_end=True
                        )

            async def gemini_to_browser():

                # session.receive() ends after each turn_complete, so it must be
                # re-entered for the whole conversation. Without this loop the
                # session closed itself after the first reply.
                while True:
                    async for response in session.receive():

                        sc = response.server_content

                        if sc:

                            if sc.model_turn and sc.model_turn.parts:

                                for part in sc.model_turn.parts:

                                    if part.inline_data and part.inline_data.data:

                                        audio = part.inline_data.data

                                        if isinstance(audio, str):
                                            audio = base64.b64decode(audio)

                                        await ws.send_json({
                                            "type": "audio",
                                            "data": base64.b64encode(audio).decode("ascii"),
                                            "mime": "audio/pcm;rate=24000"
                                        })

                            if sc.input_transcription and sc.input_transcription.text:

                                await ws.send_json({
                                    "type": "transcript",
                                    "role": "user",
                                    "text": sc.input_transcription.text
                                })

                            if sc.output_transcription and sc.output_transcription.text:

                                await ws.send_json({
                                    "type": "transcript",
                                    "role": "assistant",
                                    "text": sc.output_transcription.text
                                })

                            if sc.interrupted:
                                await ws.send_json({"type": "interrupted"})

                            if sc.turn_complete:
                                await ws.send_json({"type": "turn_complete"})

                        if response.tool_call_cancellation:
                            log.info(
                                "Tool call(s) cancelled by server (user spoke): %s",
                                response.tool_call_cancellation.ids
                            )

                        if response.tool_call:

                            responses = []

                            for call in response.tool_call.function_calls:

                                args = dict(call.args or {})

                                t0 = time.perf_counter()

                                try:
                                    # sync sqlite work: keep it off the event loop
                                    result = await asyncio.to_thread(
                                        dispatch, call.name, args
                                    )
                                except Exception as exc:
                                    log.exception("Tool %s failed", call.name)
                                    result = {
                                        "success": False,
                                        "error": f"{type(exc).__name__}: {exc}"
                                    }

                                elapsed = round(
                                    (time.perf_counter() - t0) * 1000
                                )

                                await ws.send_json({
                                    "type": "action",
                                    "name": call.name,
                                    "args": args,
                                    "result": result,
                                    "latency_ms": elapsed
                                })

                                responses.append(
                                    types.FunctionResponse(
                                        id=call.id,
                                        name=call.name,
                                        response=result
                                    )
                                )

                            await session.send_tool_response(
                                function_responses=responses
                            )

            tasks = [
                asyncio.create_task(browser_to_gemini()),
                asyncio.create_task(gemini_to_browser())
            ]

            done, pending = await asyncio.wait(
                tasks,
                return_when=asyncio.FIRST_COMPLETED
            )

            for task in pending:
                task.cancel()

            for task in done:
                exc = task.exception()

                if exc:
                    raise exc

    except WebSocketDisconnect:
        pass

    except Exception as exc:

        log.exception("Live session failed")

        try:
            await ws.send_json({
                "type": "error",
                "message": str(exc)[:500]
            })
        except Exception:
            pass

    finally:

        try:
            await ws.close()
        except Exception:
            pass
