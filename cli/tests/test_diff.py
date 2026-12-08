from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from vk import agentfs


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _definition() -> dict:
    return {
        "nodes": [
            {"id": "start", "type": "startCall", "data": {
                "name": "Greeting",
                "greeting": "Hi, this is a synthetic desk.",
                "prompt": "BASELINE_PROMPT_SECRETLY_UNIQUE",
            }},
            {"id": "router", "type": "agentNode", "data": {
                "name": "Router",
                "prompt": "BASELINE_ROUTER_PROMPT",
            }},
            {"id": "payments", "type": "agentNode", "data": {
                "name": "Payments",
                "prompt": "BASELINE_PAYMENTS_PROMPT",
            }},
            {"id": "end", "type": "endCall", "data": {
                "name": "Done",
                "prompt": "BASELINE_END_PROMPT",
            }},
        ],
        "edges": [
            {"id": "start-router", "source": "start", "target": "router", "data": {
                "label": "greeted",
                "condition": "The synthetic caller has been greeted.",
            }},
            {"id": "router-payments", "source": "router", "target": "payments", "data": {
                "label": "payments",
                "condition": "The synthetic caller asks about payments.",
            }},
            {"id": "payments-router", "source": "payments", "target": "router", "data": {
                "label": "another request",
                "condition": "The synthetic caller has another request.",
            }},
            {"id": "router-end", "source": "router", "target": "end", "data": {
                "label": "done",
                "condition": "BASELINE_ROUTE_CONDITION",
            }},
        ],
    }


def _tools() -> list[dict]:
    return [
        {
            "name": "find_slots",
            "description": "Synthetic slot lookup",
            "method": "GET",
            "url": "https://slots.invalid/before",
            "headers": {"Authorization": "Bearer {{secrets.SLOTS_KEY}}"},
            "mock": {"slots": []},
        },
        {
            "name": "old_tool",
            "description": "Synthetic old tool",
            "method": "GET",
            "url": "https://old.invalid/never-print",
            "mock": {},
        },
    ]


def _triggers() -> list[dict]:
    return [
        {
            "id": "notify-desk",
            "type": "after_call",
            "enabled": False,
            "send": {
                "via": "webhook",
                "url": "https://hooks.invalid/before",
                "headers": {"Authorization": "Bearer {{secrets.HOOK_KEY}}"},
                "payload": {"detail": "TRIGGER_PAYLOAD_NEVER_PRINT"},
            },
        },
        {"id": "old-trigger", "type": "message", "channel": "telegram", "enabled": False},
    ]


def _write_agent(folder: Path, definition: dict | None = None, tools: list[dict] | None = None,
                 triggers: list[dict] | None = None) -> None:
    agentfs.write(agentfs.Agent(
        name="Synthetic Desk",
        definition=definition if definition is not None else _definition(),
        context_variables={"first_name": "Sam"},
        tools=_tools() if tools is None else tools,
        triggers=_triggers() if triggers is None else triggers,
    ), folder)


def _repo_with_agent(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "devin@example.invalid")
    _git(tmp_path, "config", "user.name", "Synthetic Tester")
    folder = tmp_path / "agents" / "front-desk"
    _write_agent(folder)
    _git(tmp_path, "add", "agents/front-desk")
    _git(tmp_path, "commit", "-qm", "synthetic baseline")
    return folder


def _change_agent(folder: Path) -> None:
    agent = agentfs.load(folder)
    nodes = agent.definition["nodes"]
    router = next(n for n in nodes if n["id"] == "router")
    router["data"]["prompt"] = "CHANGED_ROUTER_PROMPT_NEVER_PRINT"
    agent.definition["nodes"] = [n for n in nodes if n["id"] != "payments"] + [
        {"id": "billing", "type": "agentNode", "data": {
            "name": "Billing questions",
            "prompt": "ADDED_BILLING_PROMPT_NEVER_PRINT",
        }},
    ]
    edges = [e for e in agent.definition["edges"] if "payments" not in (e["source"], e["target"])]
    next(e for e in edges if e["id"] == "router-end")["data"]["condition"] = "CHANGED_ROUTE_CONDITION_NEVER_PRINT"
    edges.append({"id": "router-billing", "source": "router", "target": "billing", "data": {
        "label": "billing question",
        "condition": "ADDED_ROUTE_CONDITION_NEVER_PRINT",
    }})
    agent.definition["edges"] = edges

    find_slots = next(t for t in agent.tools if t["name"] == "find_slots")
    find_slots["url"] = "https://slots.invalid/after-never-print"
    agent.tools = [t for t in agent.tools if t["name"] != "old_tool"] + [
        {"name": "book_slot", "description": "Synthetic booking", "method": "POST",
         "url": "https://slots.invalid/book-never-print", "mock": {"ok": True}},
    ]
    notify = next(t for t in agent.triggers if t["id"] == "notify-desk")
    notify["send"]["url"] = "https://hooks.invalid/after-never-print"
    agent.triggers = [t for t in agent.triggers if t["id"] != "old-trigger"] + [
        {"id": "reminder", "type": "message", "channel": "whatsapp", "enabled": False},
    ]
    agentfs.write(agent, folder)


def test_diff_reports_step_prompt_route_tool_and_trigger_changes_without_values(run, tmp_path):
    folder = _repo_with_agent(tmp_path)
    _change_agent(folder)
    before_status = _git(tmp_path, "status", "--porcelain").stdout

    code, out, err = run("diff", str(folder), "--against", "HEAD")

    assert code == 0 and err == ""
    assert "+ Billing questions" in out
    assert "- Payments" in out
    assert "~ Router (prompt changed)" in out
    assert '+ Router → Billing questions ("billing question")' in out
    assert "~ Router → Done (condition changed)" in out
    assert "+ book_slot" in out
    assert "- old_tool" in out
    assert "~ find_slots (url changed)" in out
    assert "can reach other services" in out
    assert "+ reminder" in out
    assert "- old-trigger" in out
    assert "~ notify-desk (send.url changed)" in out
    assert "can use secrets or contact people" in out
    forbidden = [
        "CHANGED_ROUTER_PROMPT_NEVER_PRINT",
        "ADDED_BILLING_PROMPT_NEVER_PRINT",
        "CHANGED_ROUTE_CONDITION_NEVER_PRINT",
        "ADDED_ROUTE_CONDITION_NEVER_PRINT",
        "https://slots.invalid",
        "https://hooks.invalid",
        "Bearer",
        "TRIGGER_PAYLOAD_NEVER_PRINT",
    ]
    for secret in forbidden:
        assert secret not in out
    assert _git(tmp_path, "status", "--porcelain").stdout == before_status


def test_diff_json_is_machine_readable_and_redacted(run, tmp_path):
    folder = _repo_with_agent(tmp_path)
    _change_agent(folder)

    code, out, err = run("diff", str(folder), "--against", "HEAD", "--format", "json")

    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["changed"] is True
    assert payload["against"] == "HEAD"
    assert payload["path"] == "agents/front-desk"
    assert payload["steps"]["added"] == [{"id": "billing", "name": "Billing questions"}]
    assert payload["steps"]["removed"] == [{"id": "payments", "name": "Payments"}]
    assert payload["steps"]["changed"] == [{"id": "router", "name": "Router", "fields": ["prompt"]}]
    assert payload["routes"]["added"] == [{
        "id": "router-billing", "source": "Router", "target": "Billing questions", "label": "billing question",
    }]
    assert {r["id"] for r in payload["routes"]["removed"]} == {"router-payments", "payments-router"}
    assert payload["routes"]["changed"] == [{
        "id": "router-end", "source": "Router", "target": "Done", "label": "done", "fields": ["condition"],
    }]
    assert payload["tools"]["added"] == [{"name": "book_slot"}]
    assert payload["tools"]["removed"] == [{"name": "old_tool"}]
    assert payload["tools"]["changed"] == [{"name": "find_slots", "fields": ["url"]}]
    assert payload["triggers"]["added"] == [{"id": "reminder"}]
    assert payload["triggers"]["removed"] == [{"id": "old-trigger"}]
    assert payload["triggers"]["changed"] == [{"id": "notify-desk", "fields": ["send.url"]}]
    assert "https://" not in out and "Bearer" not in out


def test_diff_nested_payloads_and_headers_stay_redacted(run, tmp_path):
    folder = _repo_with_agent(tmp_path)
    agent = agentfs.load(folder)
    find_slots = next(t for t in agent.tools if t["name"] == "find_slots")
    find_slots["headers"]["X-API-Key"] = "RAW_HEADER_VALUE_NEVER_PRINT"
    notify = next(t for t in agent.triggers if t["id"] == "notify-desk")
    notify["send"]["payload"]["detail"] = "CHANGED_PAYLOAD_NEVER_PRINT"
    agentfs.write(agent, folder)

    code, out, err = run("diff", str(folder), "--against", "HEAD", "--format", "json")

    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["tools"]["changed"] == [{"name": "find_slots", "fields": ["headers"]}]
    assert payload["triggers"]["changed"] == [{"id": "notify-desk", "fields": ["send.payload"]}]
    for raw in ("RAW_HEADER_VALUE_NEVER_PRINT", "CHANGED_PAYLOAD_NEVER_PRINT", "X-API-Key", "Authorization"):
        assert raw not in out


def test_diff_marks_webhook_steps_without_printing_endpoints(run, tmp_path):
    folder = _repo_with_agent(tmp_path)
    agent = agentfs.load(folder)
    agent.definition["nodes"].append({"id": "hook", "type": "webhook", "data": {
        "name": "Post-call webhook",
        "endpoint_url": "https://hook.invalid/before-never-print",
        "enabled": False,
    }})
    agentfs.write(agent, folder)
    _git(tmp_path, "add", "agents/front-desk")
    _git(tmp_path, "commit", "-qm", "add synthetic webhook")

    agent = agentfs.load(folder)
    hook = next(n for n in agent.definition["nodes"] if n["id"] == "hook")
    hook["data"]["endpoint_url"] = "https://hook.invalid/after-never-print"
    agentfs.write(agent, folder)

    code, out, err = run("diff", str(folder), "--against", "HEAD", "--format", "json")

    assert code == 0 and err == ""
    payload = json.loads(out)
    assert payload["steps"]["changed"] == [{
        "id": "hook",
        "name": "Post-call webhook",
        "fields": ["endpoint_url"],
        "risk": "can use secrets or contact people",
    }]
    assert "https://hook.invalid" not in out


def test_diff_no_changes(run, tmp_path):
    folder = _repo_with_agent(tmp_path)

    code, out, err = run("diff", str(folder), "--against", "HEAD")

    assert code == 0 and err == ""
    assert "no differences" in out
    code, out, err = run("diff", str(folder), "--against", "HEAD", "--format", "json")
    assert code == 0 and err == ""
    assert json.loads(out)["changed"] is False


@pytest.mark.parametrize("ref", ["missing-ref", "HEAD;touch shell-injection-proof", "-bad"])
def test_diff_unknown_or_unsafe_ref_is_a_safe_error(run, tmp_path, ref):
    folder = _repo_with_agent(tmp_path)
    proof = tmp_path / "shell-injection-proof"

    code, out, err = run("diff", str(folder), f"--against={ref}")

    assert code == 1 and out == ""
    assert "unknown git ref" in err or "unsafe git ref" in err
    assert "Traceback" not in err
    assert not proof.exists()


def test_diff_errors_when_agent_is_missing_from_ref_or_not_in_a_repo(run, tmp_path):
    folder = _repo_with_agent(tmp_path)
    empty = tmp_path / "agents" / "empty"
    empty.mkdir(parents=True)

    code, out, err = run("diff", str(empty), "--against", "HEAD")
    assert code == 1 and out == "" and "agent.yaml not found" in err

    outside = tmp_path.parent / "outside-agent"
    try:
        _write_agent(outside)
        code, out, err = run("diff", str(outside), "--against", "HEAD")
        assert code == 1 and out == ""
        assert "inside a git repository" in err
        assert "Traceback" not in err
    finally:
        if outside.exists():
            import shutil
            shutil.rmtree(outside)

    missing = tmp_path / "agents" / "missing"
    _write_agent(missing)
    code, out, err = run("diff", str(missing), "--against", "HEAD")
    assert code == 1 and out == ""
    assert "not in HEAD" in err or "no agent.yaml" in err
    assert "Traceback" not in err
