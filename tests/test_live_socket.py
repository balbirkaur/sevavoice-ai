"""Regression tests for the /ws/live gateway using a fake Gemini Live session.

The fake mimics the real SDK quirk: `session.receive()` yields ONE turn and then
returns, so the gateway has to re-enter it to survive a multi-turn conversation.
"""
import importlib
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import types

PCM = b"\x01\x00" * 120


def _audio_turn(text):
    return types.LiveServerMessage(server_content=types.LiveServerContent(
        model_turn=types.Content(parts=[types.Part(
            inline_data=types.Blob(data=PCM, mime_type="audio/pcm;rate=24000"))]),
        output_transcription=types.Transcription(text=text),
        turn_complete=True,
    ))


class FakeSession:
    def __init__(self):
        self.calls = 0
        self.sent = []
        self.tool_responses = []

    async def send_client_content(self, **kw): self.sent.append(("content", kw))
    async def send_realtime_input(self, **kw): self.sent.append(("realtime", kw))
    async def send_tool_response(self, **kw): self.tool_responses.append(kw)

    async def receive(self):
        self.calls += 1
        if self.calls == 1:      # turn 1: greeting + a tool call
            yield _audio_turn("Namaste!")
            yield types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=[
                types.FunctionCall(id="c1", name="get_available_slots", args={"date": "2099-01-05"})]))
        elif self.calls == 2:    # turn 2: only reachable if the gateway loops
            yield _audio_turn("Slots mil gaye.")
        else:
            import asyncio
            await asyncio.Event().wait()


def test_session_survives_multiple_turns(tmp_path, monkeypatch):
    from app import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    main = importlib.import_module(os.getenv("SEVA_MAIN", "app.main"))
    monkeypatch.setattr(main, "GCP_PROJECT", "test-project")

    fake = FakeSession()
    captured = {}

    @asynccontextmanager
    async def connect(**kw):
        captured.update(kw)
        yield fake

    monkeypatch.setattr(main.genai, "Client",
                        lambda **_: SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect))))

    audio, actions = 0, []
    with TestClient(main.app) as client, client.websocket_connect("/ws/live") as ws:
        for _ in range(30):
            msg = ws.receive_json()
            audio += msg["type"] == "audio"
            if msg["type"] == "action":
                actions.append(msg)
            if audio == 2:
                break

    assert audio == 2, "gateway stopped after the first turn"
    assert actions and actions[0]["result"]["available_slots"], "tool call was not executed"
    assert fake.tool_responses, "tool result was not sent back to Gemini"

    cfg = captured["config"]
    assert cfg.output_audio_transcription is not None and cfg.input_audio_transcription is not None
    assert all(f.behavior == types.Behavior.BLOCKING for f in cfg.tools[0].function_declarations)
