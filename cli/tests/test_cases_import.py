import yaml

from conftest import make_folder


CASES = [{
    "name": "Balance by phone",
    "persona": "Sam Rivera, a customer checking a made-up account balance. When asked for the account number, say 4 4 7 2 1.",
    "goal": "hear the account balance",
    "criteria": ["The system asks for the account number", "The system reads back a balance"],
    "number": "+1 555 010 2000",
    "notes": "",
}]


def test_cases_import_a_small_csv(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    script = tmp_path / "scripts.csv"
    script.write_text("name,steps\nBalance by phone,dial and answer the account menu\n", encoding="utf-8")
    engine.converted_cases = CASES

    code, out, err = run("cases", "import", str(script), "--dir", str(folder), "--yes")

    assert code == 0 and not err
    assert engine.convert_requests == [{
        "text": script.read_text(encoding="utf-8"),
        "filename": "scripts.csv",
    }]
    test_file = folder / "tests" / "balance-by-phone.yaml"
    assert "tests/balance-by-phone.yaml" in out
    assert "criteria: 2 checks" in out and "criteria are not checked" not in out
    doc = yaml.safe_load(test_file.read_text(encoding="utf-8"))
    assert doc == {
        "name": "Balance by phone",
        "caller": {
            "persona": CASES[0]["persona"],
            "goal": "hear the account balance",
        },
        "criteria": CASES[0]["criteria"],
    }
    from vk import scenario
    loaded = scenario.load(folder)
    assert loaded[0].caller["goal"] == "hear the account balance"
    assert loaded[0].expect == {}


def test_cases_import_refuses_xlsx(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    script = tmp_path / "scripts.xlsx"
    script.write_bytes(b"PK\x03\x04 zipped spreadsheet bytes")
    engine.converted_cases = CASES

    code, out, err = run("cases", "import", str(script), "--dir", str(folder), "--yes")

    assert code == 1
    assert out == ""
    assert "save it as CSV" in err
    assert not engine.convert_requests
    assert not (folder / "tests" / "balance-by-phone.yaml").exists()


def test_cases_import_a_plain_text_script(run, engine, tmp_path):
    folder = make_folder(tmp_path)
    script = tmp_path / "hammer-script.txt"
    script.write_text("TEST CASE Balance by phone\n1. DIAL +1 555 010 2000\n", encoding="utf-8")
    engine.converted_cases = CASES

    code, _, err = run("cases", "import", str(script), "--dir", str(folder), "--yes")

    assert code == 0 and not err
    assert engine.convert_requests[0]["text"].startswith("TEST CASE Balance by phone")
    assert (folder / "tests" / "balance-by-phone.yaml").exists()


def test_cases_import_asks_before_overwriting(run, engine, tmp_path, monkeypatch):
    folder = make_folder(tmp_path)
    script = tmp_path / "scripts.csv"
    script.write_text("name,steps\nBalance by phone,dial and answer\n", encoding="utf-8")
    engine.converted_cases = CASES
    test_file = folder / "tests" / "balance-by-phone.yaml"
    (folder / "tests").mkdir(exist_ok=True)
    test_file.write_text("name: keep me\n", encoding="utf-8")

    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    code, out, _ = run("cases", "import", str(script), "--dir", str(folder))
    assert code == 0
    assert "overwrite" in out.lower() and "kept existing" in out
    assert test_file.read_text(encoding="utf-8") == "name: keep me\n"

    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    code, out, _ = run("cases", "import", str(script), "--dir", str(folder))
    assert code == 0
    assert yaml.safe_load(test_file.read_text(encoding="utf-8"))["name"] == "Balance by phone"
