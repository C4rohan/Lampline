"""Client for the engine's text chat (vpengine), used by `vk test`.

Tests run on the folder as it is on disk: the agent definition is sent with
each chat, so nothing has to be saved or deployed first.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx

from .agentfs import Agent


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status
        self.message = message


class EngineClient:
    def __init__(self, url: str, agent: Agent, api_key: str | None = None, *, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None, live_tools: bool = False, model: str | None = None):
        headers = {"Accept": "application/json"}
        if api_key:
            headers["X-API-Key"] = api_key
        self.agent = agent
        self.live_tools = live_tools        # False: tools answer with their mock responses
        self.model = model                  # provider:model override (vk bench); None: the engine's configured model
        self._http = httpx.Client(base_url=f"{url.rstrip('/')}/v1", headers=headers, timeout=timeout,
                                  transport=transport)
        self._turns: dict[str, int] = {}
        self._turns_lock = threading.Lock()

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "EngineClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError(0, f"cannot reach the engine ({exc})") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail")
            except ValueError:
                detail = resp.text
            raise ApiError(resp.status_code, str(detail))
        return resp.json()

    def health(self) -> dict:
        return self._request("GET", "/health")

    def _shape(self, reply: dict, user_text: str | None) -> dict:
        """Engine reply -> the transcript shape scenario.run reads."""
        sid = reply["session_id"]
        with self._turns_lock:
            n = self._turns.get(sid, 0) + 1
            self._turns[sid] = n
        events = [{"type": e.get("type"), "payload": e} for e in reply.get("events") or []
                  if e.get("type") != "user_speech"]
        turn = {"id": f"{sid}-{n}", "status": "completed", "events": events}
        if user_text:
            turn["user_message"] = {"text": user_text}
        return {"run_id": sid, "is_completed": bool(reply.get("ended")), "cost": reply.get("cost"),
                "session_data": {"turns": [turn], "status": "completed" if reply.get("ended") else "active"},
                "engine": {k: reply.get(k) for k in ("steps", "variables", "current_step")}}

    def start_chat(self, *, initial_context: dict | None = None,
                   name: str | None = None, timeout: float = 120.0, model: str | None = None) -> dict:
        body = {"name": self.agent.name, "definition": self.agent.definition,
                "context_variables": self.agent.context_variables or {}, "context": initial_context or {},
                "tools": self.agent.tools or [], "mock_tools": not self.live_tools}
        chosen = model or self.model
        if chosen:
            body["model"] = chosen
        return self._shape(self._request("POST", "/chat/sessions", json=body, timeout=timeout), None)

    def send_chat(self, run_id: str, text: str, *, timeout: float = 120.0) -> dict:
        reply = self._request("POST", f"/chat/sessions/{run_id}/messages", json={"text": text}, timeout=timeout)
        return self._shape(reply, text)

    def caller_line(self, persona: str, goal: str, transcript: list[dict], *, timeout: float = 120.0) -> dict:
        """The next thing a model-played caller says: {line, done}."""
        return self._request("POST", "/tests/caller", json={"persona": persona, "goal": goal, "transcript": transcript},
                             timeout=timeout)

    def grade_test(self, goal: str, criteria: list[str], transcript: list[dict], *, timeout: float = 120.0) -> dict:
        """The model's verdict on a test's criteria: {goal_met, criteria: [...], summary}."""
        return self._request("POST", "/tests/grade",
                             json={"goal": goal, "criteria": criteria, "transcript": transcript},
                             timeout=timeout)

    def convert_cases(self, text: str, filename: str = "", *, timeout: float = 180.0) -> list[dict]:
        """Test cases the engine's model reads out of a test script."""
        reply = self._request("POST", "/evals/cases/convert", json={"text": text, "filename": filename}, timeout=timeout)
        cases = reply.get("cases")
        if not isinstance(cases, list):
            raise ApiError(0, "the engine returned no test cases")
        return cases

    def calls(self, agent: str = "", *, failed: bool = False, limit: int = 10, timeout: float = 60.0) -> list[dict]:
        """Recent real calls on the engine, newest first; `failed` keeps the ones a call check failed."""
        params: dict[str, Any] = {"agent": agent or self.agent.name, "limit": limit}
        if failed:
            params["grade"] = "failed"
        reply = self._request("GET", "/calls", params=params, timeout=timeout)
        calls = reply.get("calls")
        if not isinstance(calls, list):
            raise ApiError(0, "the engine returned no calls")
        return calls

    def replay_draft(self, call_id: str, *, timeout: float = 60.0) -> dict:
        """A draft test for a past call: the caller's lines as a persona, plus the agent's checks."""
        return self._request("POST", "/evals/replay", json={"call_id": call_id}, timeout=timeout)

    def end_chat(self, run_id: str) -> dict:
        return self._request("POST", f"/chat/sessions/{run_id}/end", json={})
