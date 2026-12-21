import yaml

from conftest import make_folder
from vk import scenario


CALL = {
    "id": "c-7f21",
    "started": 1796893920.0,          # the engine sends a Unix timestamp: 2026-12-10 09:12 UTC
    "channel": "phone",
    "grade_results": {
        "goal_met": False,
        "summary": "the caller hung up before the time was confirmed",
        "criteria": [
            {"criterion": "Confirm the appointment time", "passed": False, "reason": "never said the time"},
            {"criterion": "Ask for a phone number", "passed": True, "reason": "asked for it"},
        ],
    },
}

DRAFT = {
    "persona": "A caller who wants to move an appointment to Friday morning.",
    "goal": "move the appointment to Friday morning",
    "criteria": ["Confirm the appointment time", "Ask for a phone number"],
    "number": "",
    "caller": None,
    "case_id": "",
}


def test_calls_lists_the_failed_calls_of_one_agent(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]

    code, out, err = run("calls", str(folder), "--failed")

    assert code == 0 and not err
    assert "c-7f21" in out and "Confirm the appointment time" in out
    assert "2026-12-10 09:12 UTC" in out
    assert "never said the time" in out
    assert "add --to-tests" in out
    assert engine.call_asks == [{"agent": "front-desk", "limit": "10", "grade": "failed"}]
    assert not (folder / "tests").exists() or not list((folder / "tests").iterdir())


def test_calls_to_tests_writes_a_replay_that_vk_test_can_load(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]
    engine.replay_drafts = {"c-7f21": DRAFT}

    code, out, err = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 0 and not err
    written = folder / "tests" / "replay-2026-12-10-c-7f21.yaml"
    assert written.is_file()
    assert "wrote tests/replay-2026-12-10-c-7f21.yaml" in out
    assert engine.replay_asks == [{"call_id": "c-7f21"}]
    doc = yaml.safe_load(written.read_text(encoding="utf-8"))
    assert doc["name"] == "replay of call c-7f21 from 2026-12-10"
    assert doc["caller"] == {"persona": DRAFT["persona"], "goal": DRAFT["goal"]}
    assert doc["criteria"] == DRAFT["criteria"]
    loaded = scenario.load_file(written, "tests/replay-2026-12-10-c-7f21.yaml")
    assert loaded.caller["goal"] == DRAFT["goal"]


def test_calls_to_tests_refuses_personal_data_unless_allowed(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]
    engine.replay_drafts = {"c-7f21": {**DRAFT, "persona": f"{DRAFT['persona']} Their SSN is 219-09-9999."}}
    written = folder / "tests" / "replay-2026-12-10-c-7f21.yaml"

    code, out, err = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 1
    assert not written.exists()
    assert "VK201" in err and "--allow-personal-data" in err
    assert "wrote 0 replay tests, refused 1" in out

    code, out, err = run("calls", str(folder), "--failed", "--to-tests", "--allow-personal-data")

    assert code == 0 and not err
    assert written.is_file() and "219-09-9999" in written.read_text(encoding="utf-8")


def test_calls_to_tests_keeps_an_existing_replay(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]
    engine.replay_drafts = {"c-7f21": DRAFT}
    written = folder / "tests" / "replay-2026-12-10-c-7f21.yaml"
    written.parent.mkdir(exist_ok=True)
    written.write_text("name: mine\n", encoding="utf-8")

    code, out, _ = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 0
    assert "kept existing tests/replay-2026-12-10-c-7f21.yaml" in out
    assert written.read_text(encoding="utf-8") == "name: mine\n"
    assert engine.replay_asks == []


def test_calls_rerun_keeps_a_replay_written_with_personal_data_allowed(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]
    engine.replay_drafts = {"c-7f21": {**DRAFT, "persona": f"{DRAFT['persona']} Their SSN is 219-09-9999."}}
    written = folder / "tests" / "replay-2026-12-10-c-7f21.yaml"
    code, _, _ = run("calls", str(folder), "--failed", "--to-tests", "--allow-personal-data")
    assert code == 0 and written.is_file()

    code, out, err = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 0 and not err
    assert "kept existing tests/replay-2026-12-10-c-7f21.yaml" in out
    assert "refused" not in out


def test_calls_with_no_calls_says_so(run, engine, tmp_path):
    folder = make_folder(tmp_path)

    code, out, err = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 0 and not err
    assert "no failed calls for front-desk" in out


def test_calls_limit_is_one_to_fifty(run, engine, tmp_path):
    folder = make_folder(tmp_path)

    code, _, err = run("calls", str(folder), "--limit", "51")

    assert code == 1 and "--limit is 1 to 50" in err
    assert engine.call_asks == []


def test_calls_replay_a_missing_call_is_reported(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    engine.calls = [CALL]              # no draft for it: the engine answers 404

    code, out, err = run("calls", str(folder), "--failed", "--to-tests")

    assert code == 0
    assert "error: call c-7f21: no such call" in err
    assert "wrote 0 replay tests" in out


def test_a_start_time_given_as_text_or_missing_still_names_the_file():
    from vk import replay

    assert replay.file_stem({**CALL, "started": "2026-12-10T09:12:00Z"}) == "replay-2026-12-10-c-7f21"
    assert replay.file_stem({**CALL, "started": None}) == "replay-undated-c-7f21"
    assert replay.started_text({**CALL, "started": "not a time"}) == ""
