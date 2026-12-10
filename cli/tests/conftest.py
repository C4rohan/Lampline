from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import httpx
import pytest

FIXTURES = Path(__file__).parent / "fixtures"
API_KEY = "test-key"
ENGINE = "http://engine.test"


def load_fixture(name: str = "front_desk.json") -> dict:
    return json.loads((FIXTURES / name).read_text())


class FakeEngine:
    """In-memory stand-in for the engine's text chat (/v1/chat/...): a keyword "model" that follows
    an edge when its label appears in the caller's message."""

    def __init__(self):
        self.chats: dict[str, dict] = {}
        self.requests: list[tuple[str, str]] = []
        self.started: list[dict] = []
        self.caller_script: list[str] = []      # what the "model" caller says, in order; then it's done
        self.caller_asks: list[dict] = []
        self.convert_requests: list[dict] = []
        self.converted_cases: list[dict] = []
        self.grade_asks: list[dict] = []
        self.calls: list[dict] = []            # GET /calls replies (newest first)
        self.call_asks: list[dict] = []
        self.replay_asks: list[dict] = []
        self.replay_drafts: dict[str, dict] = {}   # call_id -> draft; a missing key answers 404
        self.grade_reply: dict | None = None   # else every criterion passes
        self.grade_status: int | None = None   # set to make grading fail
        self.reply_delays: dict[str, float] = {}
        self.active_replies = 0
        self.max_active_replies = 0
        self._next_session = 0
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.requests.append((request.method, request.url.path))
        if request.headers.get("X-API-Key") != API_KEY:
            return httpx.Response(401, json={"detail": "missing or wrong API key"})
        path = request.url.path.removeprefix("/v1")
        parts = path.strip("/").split("/")
        body = json.loads(request.content) if request.content else {}
        if request.method == "GET" and path == "/health":
            return httpx.Response(200, json={"ok": True, "config": {"llm": "fake", "model": "keywords"}})
        if request.method == "POST" and path == "/evals/cases/convert":
            self.convert_requests.append(body)
            return httpx.Response(200, json={"cases": self.converted_cases})
        if request.method == "GET" and path == "/calls":
            params = dict(request.url.params)
            with self._lock:
                self.call_asks.append(params)
            limit = int(params.get("limit") or 50)
            return httpx.Response(200, json={"calls": self.calls[:limit], "keeping": True, "days": 30,
                                             "recordings": False})
        if request.method == "POST" and path == "/evals/replay":
            with self._lock:
                self.replay_asks.append(body)
            draft = self.replay_drafts.get(str(body.get("call_id") or ""))
            if draft is None:
                return httpx.Response(404, json={"detail": "no such call"})
            return httpx.Response(200, json=draft)
        if request.method == "POST" and path == "/tests/grade":
            with self._lock:
                self.grade_asks.append(body)
                failed = self.grade_status
                reply = self.grade_reply
            if failed:
                return httpx.Response(failed, json={"detail": "the model couldn't grade the test: model is down"})
            if reply is None:
                reply = {"goal_met": True, "summary": "looks fine",
                         "criteria": [{"criterion": c, "passed": True, "reason": "seen in the transcript"}
                                      for c in body.get("criteria") or []]}
            return httpx.Response(200, json=reply)
        if request.method == "POST" and path == "/tests/caller":
            with self._lock:
                self.caller_asks.append(body)
                line = self.caller_script.pop(0) if self.caller_script else None
            return httpx.Response(200, json={"line": line, "done": line is None})
        if request.method == "POST" and path == "/chat/sessions":
            return httpx.Response(200, json=self._start(body))
        if parts[:2] == ["chat", "sessions"] and len(parts) == 4:
            with self._lock:
                sess = self.chats.get(parts[2])
            if sess is None:
                return httpx.Response(404, json={"detail": "no such session"})
            if parts[3] == "messages":
                if sess["ended"]:
                    return httpx.Response(409, json={"detail": "the conversation has ended"})
                with self._lock:
                    self.active_replies += 1
                    self.max_active_replies = max(self.max_active_replies, self.active_replies)
                try:
                    reply = self._reply(sess, body["text"])
                finally:
                    with self._lock:
                        self.active_replies -= 1
                return httpx.Response(200, json=reply)
            if parts[3] == "end":
                sess["ended"] = sess["ended_by_client"] = True
                return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": f"no route {request.method} {path}"})

    def _start(self, body):
        with self._lock:
            self.started.append(body)
            self._next_session += 1
            sid = f"s{self._next_session}"
        definition = body["definition"]
        start = next(n for n in definition["nodes"] if n["type"] == "startCall")
        ctx = {**(body.get("context_variables") or {}), **(body.get("context") or {})}
        greeting = start["data"].get("greeting", "")
        for k, v in ctx.items():
            greeting = greeting.replace("{{" + k + "}}", str(v))
        sess = {"id": sid, "definition": definition, "node": start["id"], "ended": False, "ended_by_client": False,
                "model": body.get("model") or "fake:keywords", "replies": 0, "cost_total": 0.0,
                "usage": {"stt_seconds": 0.0, "llm_in": 0, "llm_out": 0, "llm_cached": 0, "tts_chars": 0}}
        with self._lock:
            self.chats[sid] = sess
        return self._out(sess, [self._ev("node_transition", node_id=start["id"], node_name=start["data"]["name"]),
                                self._ev("bot_speech", text=greeting)])

    @staticmethod
    def _ev(kind, **payload):
        return {"type": kind, **payload}

    @staticmethod
    def _out(sess, events):
        cost = {"total": round(sess["cost_total"], 6), "parts": {"model input": sess["cost_total"]},
                "missing": [], "usage": sess["usage"]}
        return {"session_id": sess["id"], "events": events, "ended": sess["ended"], "current_step": sess["node"],
                "cost": cost}

    def _reply(self, sess, text):
        delay = next((seconds for fragment, seconds in self.reply_delays.items() if fragment in text), 0.0)
        if delay:
            time.sleep(delay)
        definition = sess["definition"]
        nodes = {n["id"]: n for n in definition["nodes"]}
        events, said = [], text.lower()
        if "boom" in said:
            events.append(self._ev("execution_error", message="LLM provider returned 400"))
        for _ in range(4):
            outs = [e for e in definition["edges"] if e["source"] == sess["node"]]
            node = nodes[sess["node"]]
            pick = outs[0] if node["type"] == "startCall" and len(outs) == 1 else next(
                (e for e in outs if e["data"]["label"].lower() in said), None)
            if pick is None:
                break
            tool = re.sub(r"[^a-z0-9]", "_", pick["data"]["label"].lower())
            events.append(self._ev("tool_call_started", function_name=tool, tool_call_id="t", arguments={}))
            previous = sess["node"]
            sess["node"] = pick["target"]
            target = nodes[pick["target"]]
            events.append(self._ev("node_transition", node_id=target["id"], node_name=target["data"]["name"], from_node_id=previous))
            if target["type"] == "endCall":
                sess["ended"] = True
                break
        if "lookup" in said:
            events.append(self._ev("tool_call_started", function_name="find_slots", tool_call_id="u", arguments={}))
        sess["replies"] += 1
        sess["usage"]["llm_in"] += 10
        sess["usage"]["llm_out"] += 5
        sess["cost_total"] += 0.002 if "expensive" in sess["model"] else 0.0001
        base = 100 if "fast" in sess["model"] else 300 if "slow" in sess["model"] else 200
        events.append(self._ev("turn_metrics", response_ms=None, model_ms=base + 20 * sess["replies"]))
        events.append(self._ev("bot_speech", text=f"[{nodes[sess['node']]['data']['name']}] noted: {text}"))
        return self._out(sess, events)


def make_folder(tmp_path: Path, tests: dict[str, dict] | None = None, context: dict | None = None,
                name: str = "front-desk") -> Path:
    """An agent folder from the front-desk fixture, with tests/*.yaml."""
    import yaml
    from vk import agentfs

    folder = tmp_path / "agents" / name
    agentfs.write(agentfs.Agent(name="Front Desk", definition=load_fixture(),
                                context_variables={"first_name": "Sam"} if context is None else context), folder)
    if tests is not None:
        (folder / "tests").mkdir(exist_ok=True)
        for test_name, doc in tests.items():
            (folder / "tests" / f"{test_name}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return folder


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def run(engine, monkeypatch, tmp_path, capsys):
    """Run the CLI against the fake engine; returns (exit code, stdout, stderr)."""
    from vk import cli

    monkeypatch.setenv("VK_ENGINE_URL", ENGINE)
    monkeypatch.setenv("VK_ENGINE_KEY", API_KEY)
    monkeypatch.chdir(tmp_path)
    transport = httpx.MockTransport(engine.handler)

    def _run(*argv: str):
        code = cli.main(list(argv), transport=transport)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run
