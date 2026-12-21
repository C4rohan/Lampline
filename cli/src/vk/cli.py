"""vk command line.

    vk lint agents/front-desk [--format json] [--strict]
    vk graph agents/front-desk
    vk diff agents/front-desk --against prod [--format json]  # names/fields changed since a local git ref
    vk test agents/front-desk [-k reschedule] [--url http://localhost:7860]   # tests/*.yaml through the engine's text chat
    vk bench agents/front-desk --models ollama:qwen3:4b,claude:claude-haiku-5-5  # compare models
    vk templates list | vk templates install front-desk [--dir agents/x]
    vk import dfcx|ces EXPORT [--dir agents/x]          # Dialogflow CX or CX Agent Studio export -> folder
    vk export dfcx|ces agents/front-desk [--out x.zip]  # folder -> an import for those platforms
    vk cases import scripts.csv --dir agents/front-desk # test scripts -> tests/*.yaml, through the engine
    vk calls agents/front-desk --failed --to-tests        # a failed real call -> tests/replay-<date>-<id>.yaml
    vk skills install [--target claude|agents|gemini]

Agents are folders (agent.yaml + prompts/*.md); the engine runs them as they are on disk.
Exit codes: 0 ok, 1 failure (lint errors, engine error), 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import resources
from pathlib import Path
from xml.etree import ElementTree

from vk import __version__, agentfs, replay, scenario
from vk import diff as agent_diff
from vk.engine_client import ApiError, EngineClient
from vk.lint import has_errors, lint


def _out(msg: str = "") -> None:
    print(msg)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _load_folder(path: str) -> agentfs.Agent:
    return agentfs.load(path)


def _print_findings(findings, fmt: str) -> None:
    if fmt == "json":
        _out(json.dumps([f.as_dict() for f in findings], indent=2))
        return
    if not findings:
        _out("lint: no problems found")
        return
    for f in findings:
        _out(f"{f.severity.upper():7} {f.code}  {f.where}: {f.message}")
    errors = sum(f.severity == "error" for f in findings)
    _out(f"\n{errors} error(s), {len(findings) - errors} warning(s)")


# --- commands --------------------------------------------------------------------

def _agent_folders(dirs: list[str]) -> list[Path]:
    """Each DIR is an agent folder, or a folder of agent folders like agents/: lint them all."""
    folders = []
    for arg in dirs:
        p = Path(arg)
        if (p / agentfs.AGENT_FILE).is_file():
            folders.append(p)
            continue
        if p.is_dir():
            nested = sorted(f.parent for f in p.glob(f"*/{agentfs.AGENT_FILE}"))
            if nested:
                folders.extend(nested)
                continue
            raise agentfs.FolderError(f"{p}: no {agentfs.AGENT_FILE} here or in a folder directly inside")
        raise agentfs.FolderError(f"{p / agentfs.AGENT_FILE} not found (is this an agent folder?)")
    return folders


def cmd_lint(args) -> int:
    worst = 0
    folders = _agent_folders(args.dirs)
    for folder in folders:
        agent = _load_folder(folder)
        findings = lint(agent, folder)
        if len(folders) > 1 and args.format == "text":
            _out(f"== {folder}")
        _print_findings(findings, args.format)
        if has_errors(findings) or (args.strict and findings):
            worst = 1
    return worst


_GRAPH_STYLES = {
    "startCall": ("startStep", "fill:#dcfce7,stroke:#15803d,color:#14241a"),
    "agentNode": ("agentStep", "fill:#dbeafe,stroke:#1d4ed8,color:#172554"),
    "endCall": ("endStep", "fill:#fee2e2,stroke:#b91c1c,color:#450a0a"),
    "globalNode": ("globalStep", "fill:#f3e8ff,stroke:#7e22ce,color:#3b0764"),
}


def _mermaid_label(value: object) -> str:
    text = re.sub(r"\r\n?|\n", " ", str(value))
    # Mermaid decodes decimal entities after parsing the quoted label.
    escaped = re.sub(r'["|\[\]#&<>\x60\\%]', lambda match: f"#{ord(match[0])};", text)
    return f'"{escaped}"'


def cmd_graph(args) -> int:
    definition = _load_folder(args.dir).definition
    step_ids: dict[str, str] = {}
    lines = ["flowchart TD"]
    for index, node in enumerate(definition.get("nodes") or [], start=1):
        raw_id = node.get("id")
        key = str(raw_id)
        if raw_id is None or not key.strip():
            raise agentfs.FolderError(f"step {index} needs an ID")
        if key in step_ids:
            raise agentfs.FolderError(f"duplicate step ID {key!r}")
        step_id = step_ids[key] = f"s{index}"
        name = (node.get("data") or {}).get("name") or key
        style = _GRAPH_STYLES.get(str(node.get("type")))
        suffix = f":::{style[0]}" if style else ""
        lines.append(f"    {step_id}[{_mermaid_label(name)}]{suffix}")

    for index, edge in enumerate(definition.get("edges") or [], start=1):
        if not isinstance(edge, dict):
            raise agentfs.FolderError(f"route {index} needs source and target step IDs")
        source, target = edge.get("source"), edge.get("target")
        start = step_ids.get(str(source)) if source is not None else None
        end = step_ids.get(str(target)) if target is not None else None
        if start is None or end is None:
            raise agentfs.FolderError(f"route {index} ({source!r} to {target!r}) must connect known step IDs")
        label = (edge.get("data") or {}).get("label")
        arrow = f"-->|{_mermaid_label(label)}|" if label is not None and str(label).strip() else "-->"
        lines.append(f"    {start} {arrow} {end}")

    for name, style in _GRAPH_STYLES.values():
        lines.append(f"    classDef {name} {style}")
    _out("\n".join(lines))
    return 0


def cmd_diff(args) -> int:
    folder = Path(args.dir)
    after = _load_folder(folder)
    root = agent_diff.repo_root(folder)
    try:
        rel = folder.resolve().relative_to(root).as_posix()
    except ValueError as exc:
        raise agentfs.FolderError(f"{folder} is not inside the git repository at {root}") from exc
    commit = agent_diff.resolve_ref(root, args.against)
    before = agent_diff.load_ref_agent(root, commit, rel, args.against)
    sections = agent_diff.compare(before, after)
    if args.format == "json":
        _out(json.dumps(agent_diff.payload(sections, ref=args.against, rel=rel), indent=2, ensure_ascii=False))
    else:
        _out(agent_diff.human(sections, args.against))
    return 0


SKILL_TARGETS = {"claude": ".claude/skills", "agents": ".agents/skills", "gemini": ".gemini/skills"}


def cmd_mcp(args) -> int:
    from .mcp_server import Server
    root = Path(args.dir)
    if not root.is_dir():
        _err(f"error: {root}/ isn't a folder; run vk mcp where your agents/ folder is, or pass --dir")
        return 1
    _err(f"vk mcp: serving {root.resolve()} over stdio (engine {args.url or os.environ.get('VK_ENGINE_URL') or 'http://localhost:7860'})")
    Server(root, url=args.url, transport=getattr(args, "_transport", None)).serve()
    return 0


def cmd_skills_install(args) -> int:
    dest_root = Path(args.dest or SKILL_TARGETS[args.target])
    src_root = resources.files("vk") / "skills"
    installed = []
    for skill in sorted(p for p in src_root.iterdir() if p.is_dir()):
        dest = dest_root / skill.name
        dest.mkdir(parents=True, exist_ok=True)
        with resources.as_file(skill / "SKILL.md") as src:
            shutil.copyfile(src, dest / "SKILL.md")
        installed.append(skill.name)
    _out(f"installed {', '.join(installed)} into {dest_root}/")
    return 0


def _templates() -> dict:
    root = resources.files("vk") / "templates"
    return {p.name: p for p in sorted(root.iterdir(), key=lambda p: p.name) if (p / "agent.yaml").is_file()}


def cmd_templates_list(args) -> int:
    import yaml

    for name, path in _templates().items():
        doc = yaml.safe_load((path / "agent.yaml").read_text(encoding="utf-8"))
        setup = doc.get("setup") or {}
        langs = "/".join(setup.get("languages") or [])
        tests = len([p for p in (path / "tests").iterdir()]) if (path / "tests").is_dir() else 0
        _out(f"{name:24} {setup.get('purpose', '')} [{langs}, {len(doc.get('nodes') or [])} steps, {tests} tests]")
    return 0


def _copy_tree(src, dest: Path) -> int:
    count = 0
    for item in src.iterdir():
        if item.is_dir():
            count += _copy_tree(item, dest / item.name)
        elif item.name.endswith((".yaml", ".yml", ".md")):
            (dest).mkdir(parents=True, exist_ok=True)
            (dest / item.name).write_text(item.read_text(encoding="utf-8"), encoding="utf-8")
            count += 1
    return count


def cmd_templates_install(args) -> int:
    templates = _templates()
    if args.name not in templates:
        _err(f"no template {args.name!r}; available: {', '.join(templates)}")
        return 1
    dest = Path(args.dir or f"agents/{args.name}")
    if dest.exists() and any(dest.iterdir()) and not args.force:
        _err(f"{dest} already exists and isn't empty (use --force to overwrite)")
        return 1
    count = _copy_tree(templates[args.name], dest)
    agent = agentfs.load(dest)
    if args.name_as:
        agent.name = args.name_as
        agentfs.write(agent, dest)
    _out(f"installed template {args.name} into {dest}/ [{count} files]")
    _out(f"next: edit context_variables in {dest}/agent.yaml, then `vk lint {dest}` and open it in the engine")
    return 0


def _counts(counts: dict) -> str:
    """{"flows": 2, "playbooks": 1} -> "2 flows, 1 playbook"."""
    return ", ".join(f"{v} {k[:-1] if v == 1 and k.endswith('s') else k}" for k, v in counts.items() if v)


def cmd_import(args) -> int:
    from . import importers
    from .lint import lint as run_lint

    src = Path(args.export)
    if not src.exists():
        _err(f"{src} doesn't exist")
        return 1
    try:
        agent, report = importers.convert(src, args.source, args.name or "")
    except importers.ImportError_ as exc:
        _err(f"couldn't import: {exc}")
        return 1
    if not args.name and agent.name == "Imported agent":
        agent.name = src.stem.replace("_", " ").replace("-", " ").strip() or agent.name
    dest = Path(args.dir or f"agents/{re.sub(r'[^a-z0-9]+', '-', agent.name.lower()).strip('-') or 'imported'}")
    if dest.exists() and any(dest.iterdir()) and not args.force:
        _err(f"{dest} already exists and isn't empty (use --force to overwrite)")
        return 1
    agentfs.write(agent, dest)
    (dest / "import-report.md").write_text(report.markdown(agent.name), encoding="utf-8")
    counts = _counts(report.counts)
    _out(f"imported {agent.name!r} from {report.source} into {dest}/ ({counts})")
    findings = run_lint(agent, dest)
    errors = sum(1 for f in findings if f.severity == "error")
    _out(f"{len(report.notes)} thing(s) to review in {dest}/import-report.md; lint: {errors} error(s), {len(findings) - errors} warning(s)")
    _out(f"next: read the report, `vk lint {dest}`, then test it with synthetic data")
    return 0 if not errors else 1


# --- cases import ----------------------------------------------------------------


def _script_text(path: Path) -> str:
    """Read a script as UTF-8 text, with replacement characters."""
    if path.suffix.lower() == ".xlsx":
        raise ValueError(".xlsx files are zipped spreadsheets, not readable text; save it as CSV and import the CSV")
    raw = path.read_bytes()
    if len(raw) > 2_000_000:
        raise ValueError("that file is too big; export the tests you need as text, CSV, XML or JSON")
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.strip():
        raise ValueError("the script is empty")
    return text


def _case_scenario(case: dict, index: int) -> dict:
    name = str(case.get("name") or "").strip()
    persona = str(case.get("persona") or "").strip()
    goal = str(case.get("goal") or "").strip()
    if not name or not persona or not goal:
        raise ValueError(f"converted case {index} needs a name, persona and goal")
    criteria = [str(x).strip() for x in (case.get("criteria") or []) if str(x).strip()]
    doc = {"name": name, "caller": {"persona": persona, "goal": goal}}
    if criteria:
        doc["criteria"] = criteria
    return doc


def _case_files(cases: list[dict], folder: Path) -> list[tuple[Path, dict, dict]]:
    files = []
    used = set()
    for index, case in enumerate(cases, 1):
        if not isinstance(case, dict):
            raise ValueError(f"converted case {index} isn't an object")
        doc = _case_scenario(case, index)
        base = agentfs.slugify(doc["name"], fallback=f"case-{index}")
        slug, n = base, 2
        while slug in used:
            slug = f"{base}-{n}"
            n += 1
        used.add(slug)
        files.append((folder / "tests" / f"{slug}.yaml", doc, case))
    return files


def _confirm_overwrite(count: int) -> bool:
    _out(f"overwrite {count} existing test file{'s' if count != 1 else ''}? [y/N]")
    try:
        answer = input()
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def cmd_cases_import(args) -> int:
    import yaml

    src = Path(args.file)
    if not src.is_file():
        _err(f"{src} doesn't exist")
        return 1
    folder = Path(args.dir)
    try:
        text = _script_text(src)
        agent = _load_folder(folder)
    except (OSError, ValueError, agentfs.FolderError) as exc:
        _err(f"error: {exc}")
        return 1

    url = (args.url or os.environ.get("VK_ENGINE_URL") or "http://localhost:7860").rstrip("/")
    key = os.environ.get("VK_ENGINE_KEY") or None
    with EngineClient(url, agent, key, transport=getattr(args, "_transport", None)) as client:
        try:
            cases = client.convert_cases(text, src.name)
        except ApiError as exc:
            _err(f"error: {exc.message}")
            return 1
    if not cases:
        _err("error: the engine returned no test cases")
        return 1
    try:
        files = _case_files(cases, folder)
    except ValueError as exc:
        _err(f"error: {exc}")
        return 1

    _out(f"will write {len(files)} test file{'s' if len(files) != 1 else ''} in {folder / 'tests'}:")
    for path, doc, case in files:
        rel = path.relative_to(folder)
        checks = len(doc.get("criteria") or [])
        exists = " (exists)" if path.exists() else ""
        _out(f"  {rel}: {doc['name']}{exists}")
        _out(f"    goal: {doc['caller']['goal']}; criteria: {checks} check{'s' if checks != 1 else ''}")
        if str(case.get("notes") or "").strip():
            _out(f"    note: {str(case['notes']).strip()}")

    existing = [path for path, _, _ in files if path.exists()]
    overwrite = args.yes or (not existing) or _confirm_overwrite(len(existing))
    tests = folder / "tests"
    tests.mkdir(exist_ok=True)
    written = skipped = 0
    for path, doc, _ in files:
        rel = path.relative_to(folder)
        if path.exists() and not overwrite:
            _out(f"kept existing {rel}")
            skipped += 1
            continue
        path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        _out(f"wrote {rel}")
        written += 1
    _out(f"imported {written} test case{'s' if written != 1 else ''}" +
         (f", kept {skipped} existing" if skipped else ""))
    return 0


def cmd_calls(args) -> int:
    import yaml

    folder = Path(args.folder)
    if not 1 <= args.limit <= 50:
        _err("error: --limit is 1 to 50")
        return 1
    try:
        agent = _load_folder(folder)
    except (OSError, ValueError, agentfs.FolderError) as exc:
        _err(f"error: {exc}")
        return 1

    url = (args.url or os.environ.get("VK_ENGINE_URL") or "http://localhost:7860").rstrip("/")
    key = os.environ.get("VK_ENGINE_KEY") or None
    failed_only = bool(args.failed or args.to_tests)
    name = folder.name or agent.name
    tests = folder / "tests"
    written = kept = refused = 0

    with EngineClient(url, agent, key, transport=getattr(args, "_transport", None)) as client:
        calls = client.calls(name, failed=failed_only, limit=args.limit)
        if not calls:
            _out(f"no {'failed ' if failed_only else ''}calls for {name}")
            return 0
        _out(f"{'failed ' if failed_only else ''}calls for {name} ({len(calls)}):")
        for call in calls:
            when = str(call.get("started") or "")[:19].replace("T", " ")
            _out(f"  {call.get('id')}  {when}  {call.get('channel') or ''}".rstrip())
            for check in replay.failed_checks(call):
                _out(f"    failed: {check.get('criterion')}: {check.get('reason') or 'no reason given'}")
        if not args.to_tests:
            _out("add --to-tests to keep the failed ones as tests")
            return 0

        for call in calls:
            call_id = str(call.get("id") or "")
            if not call_id:
                continue
            path = tests / f"{replay.file_stem(call)}.yaml"
            rel = path.relative_to(folder)
            if path.exists():                   # kept before: no engine round trip, no second scan
                _out(f"kept existing {rel}")
                kept += 1
                continue
            try:
                draft = client.replay_draft(call_id)
            except ApiError as exc:
                _err(f"error: call {call_id}: {exc.message}")
                continue
            doc = replay.test_doc(call, draft)
            hits = replay.personal_data(doc)
            if hits and not args.allow_personal_data:
                codes = ", ".join(sorted({hit.code for hit in hits}))
                _err(f"error: call {call_id} holds personal data ({codes}: {hits[0].label}).")
                _err("  Not written. Add --allow-personal-data if it is made-up data for a test.")
                refused += 1
                continue
            tests.mkdir(exist_ok=True)
            path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
            checks = len(doc.get("criteria") or [])
            _out(f"wrote {rel}: goal: {doc['caller']['goal']}; criteria: {checks} "
                 f"check{'s' if checks != 1 else ''}")
            written += 1

    _out(f"wrote {written} replay test{'s' if written != 1 else ''}"
         + (f", kept {kept} existing" if kept else "")
         + (f", refused {refused}" if refused else ""))
    return 1 if refused else 0


def cmd_export(args) -> int:
    from . import exporters
    from .exporters.common import safe_rel

    try:
        agent = _load_folder(args.dir)
    except agentfs.FolderError as exc:
        _err(str(exc))
        return 1
    options = {"time_zone": args.time_zone, "language": args.language} if args.target == "dfcx" else {}
    try:
        if args.folder:
            files, report = exporters.build(agent, args.target, **options)
        else:
            data, report = exporters.export(agent, args.target, **options)
    except exporters.ExportError as exc:
        _err(f"couldn't export: {exc}")
        return 1
    slug = Path(args.dir).resolve().name
    out = Path(args.out or f"{slug}-{'dialogflow-cx' if args.target == 'dfcx' else 'cx-agent-studio'}{'' if args.folder else '.zip'}")
    if out.exists() and not args.force and (out.is_file() or any(out.iterdir())):
        _err(f"{out} already exists (use --force to overwrite)")
        return 1
    if args.folder:
        root = out.resolve()
        for rel, text in files.items():
            try:
                path = (out / safe_rel(rel)).resolve()
            except exporters.ExportError as exc:
                _err(str(exc))
                return 1
            if not path.is_relative_to(root):
                _err(f"refusing to write {rel!r} outside {out}")
                return 1
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    else:
        out.write_bytes(data)
    _out(f"exported {agent.name!r} for {report.target} to {out} ({_counts(report.counts)})")
    for n in report.notes:
        _out(f"  - {n}")
    _out("import it there: " + ("Agent settings → Restore (JSON package), then Validate" if args.target == "dfcx"
                                else "Import app (or apps.importApp with validateOnly to check it first)"))
    return 0


def _run_repeated(client, sc, context, repeat: int, label: str, sink: list | None = None,
                  grade_criteria: bool = True) -> scenario.Result:
    """Run one test `repeat` times. It passes only if every run passed; when some runs fail, the first failing
    run's transcript and reasons are kept, since that's the one worth reading. Every run's transcript goes
    to `sink`, for --coverage."""
    results = []
    for _ in range(max(1, repeat)):
        try:
            result = scenario.run(client, sc, context, grade_criteria=grade_criteria)
        except ApiError as exc:
            message = f"{label} error: {exc}"
            if exc.status == 429:
                where = ("the engine's concurrent-session limit" if label == "engine"
                         else "the target's concurrent-request limit")
                message += f"; {where} was hit (lower --jobs or wait for active sessions)"
            result = scenario.Result(sc, scenario.Transcript(), [message], 0.0)
        if sink is not None:
            sink.append(result.transcript)
        results.append(result)
    if repeat <= 1:
        return results[0]
    shown = next((r for r in results if not r.passed), results[-1])
    return scenario.Result(sc, shown.transcript, shown.failures, sum(r.seconds for r in results),
                           runs=len(results), passes=sum(r.passed for r in results))


def _run_in_file_order(client, scenarios, context, repeat: int, label: str, jobs: int, sink: list | None = None,
                       grade_criteria: bool = True):
    """Run tests concurrently, but yield their results in the test files' order.

    Coverage transcripts are collected per worker and merged by the caller's thread,
    so no result or coverage list is mutated from several threads.
    """
    if jobs == 1:
        for sc in scenarios:
            yield _run_repeated(client, sc, context, repeat, label, sink, grade_criteria)
        return

    def one(sc):
        local_sink = [] if sink is not None else None
        return _run_repeated(client, sc, context, repeat, label, local_sink, grade_criteria), local_sink

    with ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="vk-test") as pool:
        for result, local_sink in pool.map(one, scenarios):
            if sink is not None:
                sink.extend(local_sink or [])
            yield result


def _mark(r: scenario.Result) -> str:
    return "FLAKY" if r.flaky else "PASS" if r.passed else "FAIL"


def _print_result(r: scenario.Result, verbose: bool) -> None:
    mark = _mark(r)
    steps = " → ".join(n["name"] or n["id"] for n in r.transcript.nodes) or "no steps"
    turns = sum(1 for who, _ in r.transcript.lines if who == "caller") if r.scenario.caller else len(r.scenario.turns)
    kind = ", model caller" if r.scenario.caller else ""
    runs = f", passed {r.passes} of {r.runs} runs" if r.passes is not None else ""
    _out(f"{mark}  {r.scenario.name}  ({turns} turn(s){kind}, {r.seconds:.1f}s{runs})  {steps}")
    for f in r.failures:
        _out(f"      - {f}")
    if verbose or not r.passed:
        for who, text in r.transcript.lines:
            _out(f"        {who:>6}: {text}")


def cmd_test(args) -> int:
    folder = Path(args.dir)
    agent = _load_folder(folder)
    try:
        scenarios = scenario.load(folder)
    except scenario.TestFileError as exc:
        _err(f"error: {exc}")
        return 1
    if args.k:
        scenarios = [s for s in scenarios if args.k.lower() in s.name.lower() or args.k in s.path]
    if not scenarios:
        _err(f"no tests found in {folder}/tests/*.yaml" + (f" matching {args.k!r}" if args.k else ""))
        return 1
    if not 1 <= args.repeat <= 10:
        _err("error: --repeat is 1 to 10")
        return 1
    if not 1 <= args.jobs <= 8:
        _err("error: --jobs is 1 to 8")
        return 1
    url = args.url or os.environ.get("VK_ENGINE_URL") or "http://localhost:7860"
    targets = [t.strip() for t in (args.target or "engine").split(",") if t.strip()]
    bad = [t for t in targets if t not in ("engine", "dfcx", "ces")]
    if bad or not targets:
        _err(f"error: --target is engine, dfcx or ces (or several, comma-separated); got {', '.join(bad) or 'nothing'}")
        return 1
    if args.coverage:
        if targets != ["engine"]:
            _err("error: --coverage only measures the engine target (not dfcx or ces)")
            return 1
        if args.format == "junit":
            _err("error: --coverage works with --format text or json, not junit")
            return 1
    if targets == ["engine"]:
        return _test_on_engine(args, agent, folder, scenarios, url.rstrip("/"))
    return _test_targets(args, agent, folder, scenarios, url.rstrip("/"), targets)


def _summary(results) -> str:
    flaky = sum(r.flaky for r in results)
    failed = sum(not r.passed for r in results) - flaky
    return f"{sum(r.passed for r in results)} passed, {failed} failed" + (f", {flaky} flaky" if flaky else "")


def _test_failed(args, result: scenario.Result) -> bool:
    return not result.passed and not (result.flaky and args.allow_flaky)


def _code(args, results) -> int:
    """1 when anything failed. A flaky test counts as failing too, unless --allow-flaky."""
    return int(any(_test_failed(args, result) for result in results))


_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _engine_error(result: scenario.Result) -> bool:
    """The run broke on the engine's side (a model, key or connection error), so the agent wasn't really tested."""
    return any(f.startswith("engine error:") for f in result.failures)


def _print_junit(args, by_target: dict[str, list[scenario.Result]]) -> None:
    """Write one XML test suite per target and a test case per scenario file."""
    report = ElementTree.Element("testsuites")
    total_tests = total_failures = total_errors = 0
    for target, results in by_target.items():
        broken = [r for r in results if _test_failed(args, r)]
        errors = sum(_engine_error(r) for r in broken)       # the engine or model failed, not the agent
        failures = len(broken) - errors
        total_tests += len(results)
        total_failures += failures
        total_errors += errors
        suite = ElementTree.SubElement(report, "testsuite", name=target, tests=str(len(results)),
                                       failures=str(failures), errors=str(errors), skipped="0",
                                       time=f"{sum(r.seconds for r in results):.3f}")
        for result in results:
            test_file = _XML_INVALID.sub("\ufffd", Path(result.scenario.path).name)
            case = ElementTree.SubElement(suite, "testcase", name=_XML_INVALID.sub("\ufffd", result.scenario.name),
                                          classname=f"{target}.{test_file}", file=test_file,
                                          time=f"{result.seconds:.3f}")
            transcript = [f"{who}: {text}" for who, text in result.transcript.lines]
            failure_text = _XML_INVALID.sub("\ufffd", "\n".join(result.failures))
            if _test_failed(args, result):
                kind = "error" if _engine_error(result) else "failure"
                first = _XML_INVALID.sub("\ufffd", (result.failures or [""])[0])[:500]
                ElementTree.SubElement(case, kind, message=first).text = failure_text
            elif result.flaky:
                transcript.append(f"Flaky (allowed): {result.passes} of {result.runs} runs passed\n{failure_text}")
            ElementTree.SubElement(case, "system-out").text = _XML_INVALID.sub("\ufffd", "\n".join(transcript))
    report.set("tests", str(total_tests))
    report.set("failures", str(total_failures))
    report.set("errors", str(total_errors))
    report.set("skipped", "0")
    _out(ElementTree.tostring(report, encoding="us-ascii", xml_declaration=True).decode("ascii"))


def _print_coverage(cov: dict) -> None:
    steps, routes = cov["steps"], cov["routes"]
    _out(f"coverage: {steps['covered']} of {steps['total']} steps, {routes['covered']} of {routes['total']} routes")
    if steps["never_reached"]:
        _out("  never reached: " + ", ".join(s["name"] for s in steps["never_reached"]))
    if routes["never_taken"]:
        _out("  routes not taken: " + ", ".join(r["text"] for r in routes["never_taken"]))


def _report(args, results, cov: dict | None = None) -> int:
    if args.format == "json":
        payload = [r.as_dict() for r in results]
        _out(json.dumps({"results": payload, "coverage": cov} if cov is not None else payload,
                        indent=2, ensure_ascii=False))
    elif args.format == "junit":
        _print_junit(args, {"engine": results})
    else:
        _out("\n" + _summary(results))
        if cov is not None:
            _print_coverage(cov)
    return _code(args, results)


def _test_on_engine(args, agent, folder: Path, scenarios, url: str) -> int:
    """Run tests on the engine with the folder as it is on disk."""
    findings = lint(agent, folder)
    if has_errors(findings):
        _print_findings([f for f in findings if f.severity == "error"], "text")
        _err("\nnot testing: fix the lint errors above")
        return 1
    key = os.environ.get("VK_ENGINE_KEY") or None
    with EngineClient(url, agent, key, live_tools=args.live_tools, transport=getattr(args, "_transport", None)) as c:
        try:
            info = c.health()
        except ApiError as exc:
            _err(f"error: {exc.message}")
            return 1
        if args.format == "text":
            cfg = info.get("config") or {}
            _out(f"engine {url}: {cfg.get('llm')} {cfg.get('model')}\n")
        transcripts: list | None = [] if args.coverage else None
        results = []
        for result in _run_in_file_order(c, scenarios, agent.context_variables, args.repeat, "engine",
                                         args.jobs, transcripts, grade_criteria=not args.no_criteria):
            results.append(result)
            if args.format == "text":
                _print_result(result, args.verbose)
    cov = scenario.coverage(agent.definition, transcripts) if transcripts is not None else None
    return _report(args, results, cov)


def _test_targets(args, agent, folder: Path, scenarios, url: str, targets: list[str]) -> int:
    """Run the same tests on the engine and/or a live Google agent, with a side-by-side summary."""
    from . import google_targets as gt

    if any(t != "engine" for t in targets) and not args.agent:
        _err("error: --agent names the Google agent: projects/P/locations/L/agents/ID (dfcx) or .../apps/ID (ces)")
        return 1
    if "dfcx" in targets and "ces" in targets:
        _err("error: test one Google agent at a time (dfcx or ces)")
        return 1
    findings = lint(agent, folder)
    if has_errors(findings):
        _print_findings([f for f in findings if f.severity == "error"], "text")
        _err("\nnot testing: fix the lint errors above")
        return 1
    key = os.environ.get("VK_ENGINE_KEY") or None
    transport = getattr(args, "_transport", None)
    needs_engine = "engine" in targets or any(
        sc.caller or (sc.criteria and not args.no_criteria) for sc in scenarios)
    engine = EngineClient(url, agent, key, live_tools=args.live_tools, transport=transport) if needs_engine else None
    by_target: dict[str, list] = {}
    try:
        if engine is not None:
            try:
                engine.health()
            except ApiError as exc:
                _err(f"error: {exc.message}" + ("" if "engine" in targets else
                                                 " (the engine plays the caller or grades the criteria in these tests)"))
                return 1
        for target in targets:
            if target == "engine":
                client, label = engine, f"engine {url}"
            else:
                token = gt.access_token()
                kw = {"token": token, "engine": engine, "transport": transport}
                client = (gt.DialogflowCX(args.agent, environment=args.environment or "", language=args.language, **kw)
                          if target == "dfcx" else gt.CXAgentStudio(args.agent, deployment=args.deployment or "", **kw))
                if engine is not None:          # criteria are graded by the engine's model, whichever target ran
                    client.grade_test = engine.grade_test
                label = f"{client.target} {args.agent}"
            if args.format == "text":
                _out(f"== {label}\n")
            results = []
            for result in _run_in_file_order(client, scenarios, agent.context_variables, args.repeat, target, args.jobs,
                                              grade_criteria=not args.no_criteria):
                results.append(result)
                if args.format == "text":
                    _print_result(result, args.verbose)
            if target != "engine":
                client.close()
            by_target[target] = results
            if args.format == "text":
                _out("\n" + _summary(results) + "\n")
    finally:
        if engine is not None:
            engine.close()
    if args.format == "json":
        _out(json.dumps({t: [r.as_dict() for r in rs] for t, rs in by_target.items()}, indent=2, ensure_ascii=False))
    elif args.format == "junit":
        _print_junit(args, by_target)
    elif len(by_target) > 1:
        names = list(by_target)
        width = max(len(sc.name) for sc in scenarios)
        _out("Side by side")
        _out("  " + "test".ljust(width) + "  " + "  ".join(n.ljust(6) for n in names))
        for i, sc in enumerate(scenarios):
            marks = [_mark(by_target[n][i]) for n in names]
            differ = "  ← differs" if len(set(marks)) > 1 else ""
            _out("  " + sc.name.ljust(width) + "  " + "  ".join(m.ljust(6) for m in marks) + differ)
    return _code(args, [r for rs in by_target.values() for r in rs])


# --- bench -------------------------------------------------------------------

def _bench_models(value: str) -> list[str]:
    models = []
    for raw in (value or "").split(","):
        spec = raw.strip()
        if not spec:
            continue
        provider, sep, model = spec.partition(":")
        if not sep or not provider.strip() or not model.strip() or any(c.isspace() for c in provider):
            raise ValueError(f"{spec!r} is not provider:model")
        if spec not in models:
            models.append(spec)
    return models


def _percentile_ms(values: list[int], pct: int) -> int | None:
    vals = sorted(v for v in values if isinstance(v, (int, float)))
    if not vals:
        return None
    import math
    return int(round(vals[max(1, math.ceil(pct / 100 * len(vals))) - 1]))


def _bench_row(model: str, results: list[scenario.Result]) -> dict:
    latencies = [ms for r in results for ms in r.transcript.latencies]
    costs, missing = [], set()
    for r in results:
        cost = r.transcript.cost or {}
        total = cost.get("total")
        if isinstance(total, (int, float)):
            costs.append(float(total))
        missing.update(str(m) for m in cost.get("missing") or [])
    return {
        "model": model,
        "passed": sum(r.passed for r in results),
        "total": len(results),
        "p50_ms": _percentile_ms(latencies, 50),
        "p95_ms": _percentile_ms(latencies, 95),
        "cost_per_call": round(sum(costs) / len(costs), 6) if costs else None,
        "cost_missing": sorted(missing),
        "results": [r.as_dict() for r in results],
    }


def _fmt_ms(value: int | None) -> str:
    if value is None:
        return "—"
    return f"{value / 1000:.1f} s" if value >= 1000 else f"{value} ms"


def _fmt_cost(row: dict) -> str:
    cost = row.get("cost_per_call")
    if cost is None:
        return "—"
    suffix = "+" if row.get("cost_missing") else ""
    return f"${cost:.4f}{suffix}" if cost >= 0.00005 else f"${cost:.6f}{suffix}"


def _bench_markdown(rows: list[dict]) -> str:
    lines = [
        "| Model | Tests passed | p50 response | p95 response | Est. cost/call |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in rows:
        model = row["model"].replace("|", "\\|")
        lines.append(f"| `{model}` | {row['passed']}/{row['total']} | {_fmt_ms(row['p50_ms'])} | "
                     f"{_fmt_ms(row['p95_ms'])} | {_fmt_cost(row)} |")
    lines.append("\nText chat: model response time only; cost estimates exclude speech and phone time.")
    return "\n".join(lines)


def _bench_text(rows: list[dict]) -> str:
    width = max([len(r["model"]) for r in rows] + [5])
    lines = [f"{'model':<{width}}  tests   p50      p95      est cost/call",
             f"{'-' * width}  -----   -------  -------  -------------"]
    for row in rows:
        lines.append(f"{row['model']:<{width}}  {row['passed']}/{row['total']:<5} {_fmt_ms(row['p50_ms']):<8} "
                     f"{_fmt_ms(row['p95_ms']):<8} {_fmt_cost(row)}")
    lines.append("\ntext chat: model response time only; cost estimates exclude speech and phone time")
    return "\n".join(lines)


def cmd_bench(args) -> int:
    folder = Path(args.dir)
    agent = _load_folder(folder)
    try:
        scenarios = scenario.load(folder)
    except scenario.TestFileError as exc:
        _err(f"error: {exc}")
        return 1
    if not scenarios:
        _err(f"no tests found in {folder}/tests/*.yaml")
        return 1
    try:
        models = _bench_models(args.models)
    except ValueError as exc:
        _err(f"error: {exc}; use --models provider:model[,provider:model...], like ollama:qwen3:4b,claude:claude-haiku-5-5")
        return 1
    if not models:
        _err("error: --models needs at least one provider:model")
        return 1
    findings = lint(agent, folder)
    if has_errors(findings):
        _print_findings([f for f in findings if f.severity == "error"], "text")
        _err("\nnot benching: fix the lint errors above")
        return 1

    url = (args.url or os.environ.get("VK_ENGINE_URL") or "http://localhost:7860").rstrip("/")
    key = os.environ.get("VK_ENGINE_KEY") or None
    transport = getattr(args, "_transport", None)
    rows = []
    for model in models:
        with EngineClient(url, agent, key, live_tools=args.live_tools, transport=transport, model=model) as client:
            try:
                client.health()
            except ApiError as exc:
                _err(f"error: {exc.message}")
                return 1
            results = [_run_repeated(client, sc, agent.context_variables, 1, model) for sc in scenarios]
            rows.append(_bench_row(model, results))

    if args.format == "json":
        payload = {"agent": agent.name, "scope": "text chat: model response time only", "models": rows}
        _out(json.dumps(payload, indent=2, ensure_ascii=False))
    elif args.format == "markdown":
        _out(_bench_markdown(rows))
    else:
        _out(_bench_text(rows))
    return 0


# --- parser ----------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vk", description="Build, check and test voice agent folders from the terminal.")
    p.add_argument("--version", action="version", version=f"vk {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("lint", help="check agent folders offline")
    s.add_argument("dirs", nargs="+", metavar="DIR",
                   help="agent folders, or folders of agent folders (agents/ lints every agent in it)")
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.add_argument("--strict", action="store_true", help="fail on warnings too")
    s.set_defaults(func=cmd_lint)

    s = sub.add_parser("graph", help="print an agent folder as a Mermaid flowchart")
    s.add_argument("dir")
    s.set_defaults(func=cmd_graph)

    s = sub.add_parser("diff", help="summarize agent changes since a local git ref (offline, read-only)")
    s.add_argument("dir", help="the agent folder as it is on disk now")
    s.add_argument("--against", required=True, metavar="REF",
                   help="an existing local git ref to compare with, like prod or HEAD~1")
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.set_defaults(func=cmd_diff)

    s = sub.add_parser("bench", help="compare models by pass count, response time and estimated cost")
    s.add_argument("dir")
    s.add_argument("--models", required=True, metavar="LIST",
                   help="comma-separated provider:model list, like ollama:qwen3:4b,claude:claude-haiku-5-5")
    s.add_argument("--url", "--engine", dest="url", metavar="URL",
                   help="the engine (default: VK_ENGINE_URL or http://localhost:7860)")
    s.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    s.add_argument("--live-tools", action="store_true",
                   help="call tools' real services instead of their mock responses")
    s.set_defaults(func=cmd_bench)

    s = sub.add_parser("test", help="run the folder's tests/*.yaml conversations on the engine")
    s.add_argument("dir")
    s.add_argument("-k", help="only run tests whose name or file contains this text")
    s.add_argument("--url", "--engine", dest="url", metavar="URL",
                   help="the engine (default: VK_ENGINE_URL or http://localhost:7860); the folder runs as it is on disk")
    s.add_argument("--format", choices=["text", "json", "junit"], default="text")
    s.add_argument("-v", "--verbose", action="store_true", help="print transcripts of passing tests too")
    s.add_argument("--repeat", type=int, default=1, metavar="N",
                   help="run every test N times (1-10); a test that passes only some of the time is reported as flaky")
    s.add_argument("--jobs", type=int, default=1, metavar="N",
                   help="run up to N test files at once (1-8); output stays in file order")
    s.add_argument("--allow-flaky", action="store_true", help="with --repeat: flaky tests don't fail the run")
    s.add_argument("--coverage", action="store_true",
                   help="after the run, list the steps and routes no test went through (engine target only)")
    s.add_argument("--no-criteria", action="store_true",
                   help="don't grade a test's criteria: list with the engine's model")
    s.add_argument("--live-tools", action="store_true",
                   help="call tools' real services instead of their mock responses")
    s.add_argument("--target", default="engine", metavar="TARGETS",
                   help="where to run: engine (default), dfcx or ces, or several, like engine,dfcx (side by side)")
    s.add_argument("--agent", metavar="RESOURCE",
                   help="the Google agent: projects/P/locations/L/agents/ID (dfcx) or projects/P/locations/L/apps/ID (ces); "
                        "uses your own `gcloud auth print-access-token` or VK_GOOGLE_TOKEN")
    s.add_argument("--environment", help="dfcx: an environment ID (default: the draft)")
    s.add_argument("--deployment", help="ces: a deployment ID")
    s.add_argument("--language", default="en", help="dfcx: the language code (default en)")
    s.set_defaults(func=cmd_test)

    templates = sub.add_parser("templates", help="starter agents")
    tsub = templates.add_subparsers(dest="templates_command", required=True)
    s = tsub.add_parser("list", help="list bundled starter agents")
    s.set_defaults(func=cmd_templates_list)
    s = tsub.add_parser("install", help="copy a starter agent into a folder")
    s.add_argument("name")
    s.add_argument("--dir", help="target folder (default: agents/<template>)")
    s.add_argument("--name", dest="name_as", metavar="AGENT_NAME", help="name for the new agent")
    s.add_argument("--force", action="store_true", help="overwrite a non-empty folder")
    s.set_defaults(func=cmd_templates_install)

    s = sub.add_parser("import", help="convert a Dialogflow CX or CX Agent Studio export into an agent folder (offline)")
    s.add_argument("source", choices=["dfcx", "ces", "auto"], help="dfcx = Dialogflow CX JSON package, ces = CX Agent Studio app export")
    s.add_argument("export", help="the exported .zip, or the unzipped folder")
    s.add_argument("--dir", help="target folder (default: agents/<agent-name>)")
    s.add_argument("--name", help="name for the new agent")
    s.add_argument("--force", action="store_true", help="overwrite a non-empty folder")
    s.set_defaults(func=cmd_import)

    cases = sub.add_parser("cases", help="test cases for agent folders")
    csub = cases.add_subparsers(dest="cases_command", required=True)
    s = csub.add_parser("import", help="turn Hammer, Cyara, spreadsheet or plain-text test scripts into tests/*.yaml")
    s.add_argument("file", help="the test script (text, CSV, XML or JSON; save .xlsx as CSV first)")
    s.add_argument("--dir", required=True, help="the agent folder whose tests/ receives the cases")
    s.add_argument("--url", "--engine", dest="url", metavar="URL",
                   help="the engine (default: VK_ENGINE_URL or http://localhost:7860)")
    s.add_argument("--yes", action="store_true", help="overwrite existing test files without asking")
    s.set_defaults(func=cmd_cases_import)

    s = sub.add_parser("calls", help="recent real calls on the engine, and keep the failed ones as tests")
    s.add_argument("folder", help="the agent folder whose calls to read")
    s.add_argument("--failed", action="store_true", help="only calls whose call checks failed")
    s.add_argument("--to-tests", action="store_true",
                   help="write each failed call as tests/replay-<date>-<id>.yaml (implies --failed)")
    s.add_argument("--limit", type=int, default=10, help="how many calls to read, 1 to 50 (default 10)")
    s.add_argument("--allow-personal-data", action="store_true",
                   help="write a replay that holds personal data (VK2xx); the person's decision")
    s.add_argument("--url", "--engine", dest="url", metavar="URL",
                   help="the engine (default: VK_ENGINE_URL or http://localhost:7860)")
    s.set_defaults(func=cmd_calls)

    s = sub.add_parser("export", help="write an agent folder as a Dialogflow CX or CX Agent Studio import (offline)")
    s.add_argument("target", choices=["dfcx", "ces"], help="dfcx = Dialogflow CX JSON package (playbooks), ces = CX Agent Studio app")
    s.add_argument("dir", help="the agent folder")
    s.add_argument("--out", help="the .zip to write (default: <folder>-<target>.zip)")
    s.add_argument("--folder", action="store_true", help="write the files into a folder instead of a zip")
    s.add_argument("--time-zone", default="America/New_York", help="Dialogflow CX: the agent's time zone")
    s.add_argument("--language", default="en", help="Dialogflow CX: the agent's default language")
    s.add_argument("--force", action="store_true", help="overwrite")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("mcp", help="serve the agent folders and their tests to MCP clients (Claude Desktop, Cursor), over stdio")
    s.add_argument("--dir", default="agents", help="the folder of agent folders (default: agents)")
    s.add_argument("--url", "--engine", dest="url", metavar="URL",
                   help="the engine, for run_tests and list_failed_calls (default: VK_ENGINE_URL or http://localhost:7860)")
    s.set_defaults(func=cmd_mcp)

    skills = sub.add_parser("skills", help="coding-agent skills")
    ssub = skills.add_subparsers(dest="skills_command", required=True)
    s = ssub.add_parser("install", help="copy vk's skills into this project")
    s.add_argument("--target", choices=sorted(SKILL_TARGETS), default="claude")
    s.add_argument("--dest", help="custom destination folder")
    s.set_defaults(func=cmd_skills_install)
    return p


def main(argv: list[str] | None = None, *, transport=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args._transport = transport          # tests: a fake HTTP transport for the engine client
    try:
        return args.func(args)
    except agentfs.FolderError as exc:
        _err(f"error: {exc}")
        return 1
    except ApiError as exc:
        _err(f"error: {exc}")
        return 1
    except BrokenPipeError:
        # The reader went away (`vk templates list | head`). Not an error: stop quietly, and point stdout
        # at nothing so Python's exit doesn't complain while flushing it.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
