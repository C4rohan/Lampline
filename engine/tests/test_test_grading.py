"""The /v1/tests/grade endpoint: `vk test` grades a test file's `criteria:` list with the engine's model."""

import json

import httpx
import pytest

from vpengine.server import Engine, create_app


class ScriptedLLM:
    """Answers the grader with fixed JSON, the way a model with structured output would."""

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    async def run_inference(self, ctx, **kw):
        self.asked.append((ctx, kw))
        return self.reply


@pytest.fixture
async def c(cfg, agents_dir):
    engine = Engine(agents_dir, cfg)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(engine)), base_url="http://localhost",
                                 timeout=30) as client:
        client.engine = engine
        yield client


BODY = {"goal": "move the cleaning to Friday", "criteria": ["The agent offers a new day", "The agent confirms it"],
        "transcript": [{"who": "agent", "text": "Which day works?"}, {"who": "caller", "text": "Friday."}]}


async def test_grades_each_criterion_and_keeps_the_order(c):
    llm = ScriptedLLM(json.dumps({"goal_met": True, "summary": "done", "criteria": [
        {"criterion": "The agent offers a new day", "passed": True, "reason": "it asked which day"},
        {"criterion": "The agent confirms it", "passed": False, "reason": "it never read the day back"}]}))
    c.engine.llm_factory = lambda: llm
    r = await c.post("/v1/tests/grade", json=BODY)
    assert r.status_code == 200, r.text
    out = r.json()
    assert set(out) == {"goal_met", "criteria", "summary"}
    assert [x["criterion"] for x in out["criteria"]] == BODY["criteria"]
    assert [x["passed"] for x in out["criteria"]] == [True, False]
    assert out["criteria"][1]["reason"] == "it never read the day back"
    assert "move the cleaning to Friday" in llm.asked[0][0].messages[0]["content"]
    assert "Caller: Friday." in llm.asked[0][0].messages[0]["content"]


async def test_an_ungraded_criterion_is_not_a_pass(c):
    c.engine.llm_factory = lambda: ScriptedLLM(json.dumps({"goal_met": True, "summary": "", "criteria": []}))
    out = (await c.post("/v1/tests/grade", json=BODY)).json()
    assert [x["passed"] for x in out["criteria"]] == [False, False]
    assert out["criteria"][0]["reason"] == "not graded"


async def test_bad_bodies_are_refused(c):
    assert (await c.post("/v1/tests/grade", json={**BODY, "criteria": []})).status_code == 422
    assert (await c.post("/v1/tests/grade", json={**BODY, "criteria": "a check"})).status_code == 422
    assert (await c.post("/v1/tests/grade", json={**BODY, "transcript": "it was fine"})).status_code == 422
    assert (await c.post("/v1/tests/grade", json={**BODY, "criteria": [f"check {i}" for i in range(13)]})).status_code == 422


async def test_a_model_failure_is_reported_not_swallowed(c):
    class Broken:
        async def run_inference(self, ctx, **kw):
            raise RuntimeError("the model is down")

    c.engine.llm_factory = lambda: Broken()
    assert (await c.post("/v1/tests/grade", json=BODY)).status_code == 502
