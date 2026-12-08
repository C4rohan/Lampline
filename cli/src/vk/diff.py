"""Read-only summaries of what changed in an agent folder since a git ref.

Only local git objects are read. The report names steps, routes, tools and
triggers and names the fields that changed; it never prints prompt text,
addresses, headers, credentials or tool/trigger payloads.
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from . import agentfs

MAX_TOTAL_BYTES = 25 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 2_000
GIT_TIMEOUT_SECONDS = 10
RISK_TOOLS = "can reach other services"
RISK_REACH = "can use secrets or contact people"

# Only these structural mappings are opened one level deeper (so send.url and
# mcp.url stand out). Other nested mappings are reported as one field: their
# inner keys can be caller data, credential labels or contact details.
_STRUCTURAL_NESTED_KEYS = {"send", "recipients_from", "mcp"}


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("GIT_"):
            env.pop(key)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_NO_LAZY_FETCH"] = "1"       # a partial clone must not fetch missing objects
    env["GIT_LITERAL_PATHSPECS"] = "1"   # agent folder names are paths, never glob patterns
    return env


def _git(repo: Path, args: list[str], input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise agentfs.FolderError(f"couldn't read the local git repository: {exc}") from exc


def _git_text(repo: Path, args: list[str]) -> tuple[int, str, str]:
    result = _git(repo, args)
    return (
        result.returncode,
        result.stdout.decode("utf-8", "replace"),
        result.stderr.decode("utf-8", "replace"),
    )


def repo_root(folder: Path) -> Path:
    code, out, _ = _git_text(folder, ["rev-parse", "--show-toplevel"])
    if code or not out.strip():
        raise agentfs.FolderError(f"{folder} is not inside a git repository")
    return Path(out.strip()).resolve()


def resolve_ref(repo: Path, ref: str) -> str:
    if not ref.strip() or ref.startswith("-") or any(ord(c) < 32 or ord(c) == 127 for c in ref):
        raise agentfs.FolderError(f"unsafe git ref {ref!r}")
    code, out, _ = _git_text(repo, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
    if code or not out.strip():
        raise agentfs.FolderError(f"unknown git ref {ref!r} in this repository")
    return out.strip()


def _tree_entries(repo: Path, commit: str, rel: str) -> list[dict]:
    """Regular files below rel, keyed by object id so contents are exact git blobs."""
    result = _git(repo, ["ls-tree", "-r", "-l", "-z", commit, "--", rel])
    if result.returncode:
        raise agentfs.FolderError(f"couldn't read {rel!r} at that ref; the local git object may be missing")
    records = [r for r in result.stdout.split(b"\0") if r]
    if len(records) > MAX_FILES:
        raise agentfs.FolderError(f"{rel}: too many files to diff (limit {MAX_FILES})")
    entries = []
    total = 0
    for record in records:
        meta, _, name = record.partition(b"\t")
        parts = meta.split()
        if len(parts) < 4 or parts[1] != b"blob" or parts[0] not in (b"100644", b"100664", b"100755"):
            raise agentfs.FolderError(
                "the git ref uses a symlink, submodule or special file in this agent; diff only reads regular files"
            )
        try:
            size = int(parts[3])
        except ValueError:
            size = 0
        if size > MAX_FILE_BYTES:
            raise agentfs.FolderError(f"{rel}: a file is too large to diff (limit {MAX_FILE_BYTES // (1024 * 1024)} MB)")
        total += size
        oid = parts[2].decode("ascii", "replace")
        full_path = os.fsdecode(name)
        if rel in ("", "."):
            inner = full_path
        else:
            prefix = rel.rstrip("/") + "/"
            if not full_path.startswith(prefix):
                raise agentfs.FolderError("git returned a path outside the agent folder")
            inner = full_path[len(prefix):]
        entries.append({"oid": oid, "path": inner, "size": size})
    if total > MAX_TOTAL_BYTES:
        raise agentfs.FolderError(f"{rel}: agent is too large to diff (limit {MAX_TOTAL_BYTES // (1024 * 1024)} MB)")
    return entries


def _safe_member_target(root: Path, name: str) -> Path:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise agentfs.FolderError("the git object names an unsafe path")
    parts = [part for part in path.parts if part not in ("", ".")]
    if not parts:
        return root
    target = root.joinpath(*parts).resolve()
    if not target.is_relative_to(root):
        raise agentfs.FolderError("the git object names an unsafe path")
    return target


def _read_blobs(repo: Path, entries: list[dict]) -> dict[str, bytes]:
    """Read exact blob bytes in one local cat-file batch; never export-filtered or fetched."""
    oids = list(dict.fromkeys(entry["oid"] for entry in entries))
    input_bytes = ("\n".join(oids) + "\n").encode("ascii")
    result = _git(repo, ["cat-file", "--batch"], input_bytes=input_bytes)
    if result.returncode:
        raise agentfs.FolderError("couldn't read the agent's local git objects")
    stream = io.BytesIO(result.stdout)
    blobs: dict[str, bytes] = {}
    for oid in oids:
        header = stream.readline()
        parts = header.split()
        if len(parts) < 3 or parts[0].decode("ascii", "replace") != oid or parts[1] != b"blob":
            raise agentfs.FolderError("a local git object for that ref is missing; fetch it before diffing")
        try:
            size = int(parts[2])
        except ValueError as exc:
            raise agentfs.FolderError("couldn't read a local git object header") from exc
        data = stream.read(size)
        if len(data) != size or stream.read(1) != b"\n":
            raise agentfs.FolderError("couldn't read a complete local git object")
        blobs[oid] = data
    return blobs


def load_ref_agent(repo: Path, commit: str, rel: str, ref: str) -> agentfs.Agent:
    """Load an agent folder from exact local git objects without changing the worktree."""
    entries = _tree_entries(repo, commit, rel)
    if not entries:
        raise agentfs.FolderError(f"{rel} is not in {ref} (no files)")
    blobs = _read_blobs(repo, entries)
    with tempfile.TemporaryDirectory(prefix="vk-diff-") as temp:
        root = Path(temp).resolve()
        for entry in entries:
            target = _safe_member_target(root, entry["path"])
            if target.exists():
                raise agentfs.FolderError("the git object names the same path twice")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blobs[entry["oid"]])
        if not (root / agentfs.AGENT_FILE).is_file():
            raise agentfs.FolderError(f"{rel} is not in {ref} (no {agentfs.AGENT_FILE})")
        return agentfs.load(root)


def changed_fields(before: Any, after: Any, prefix: str = "") -> list[str]:
    """Dotted field paths only, never the before/after values."""
    if before == after:
        return []
    key = prefix.rsplit(".", 1)[-1]
    if isinstance(before, dict) and isinstance(after, dict) and (not prefix or key in _STRUCTURAL_NESTED_KEYS):
        fields: list[str] = []
        for name in sorted(set(before) | set(after), key=str):
            path = f"{prefix}.{name}" if prefix else str(name)
            if name not in before:
                fields.append(path)
            elif name not in after:
                fields.append(path)
            else:
                fields.extend(changed_fields(before[name], after[name], path))
        return fields
    return [prefix] if prefix else ["value"]


def _index_nodes(nodes: list[dict], source: str) -> tuple[dict[str, dict], list[str]]:
    indexed: dict[str, dict] = {}
    order: list[str] = []
    for index, node in enumerate(nodes, start=1):
        if not isinstance(node, dict) or node.get("id") is None or not str(node.get("id")).strip():
            raise agentfs.FolderError(f"{source}: step {index} needs an ID before it can be diffed")
        key = str(node.get("id"))
        if key in indexed:
            raise agentfs.FolderError(f"{source}: duplicate step ID {key!r}")
        indexed[key] = node
        order.append(key)
    return indexed, order


def _index_named(items: list[dict], key: str, kind: str, source: str) -> tuple[dict[str, dict], list[str]]:
    indexed: dict[str, dict] = {}
    order: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not str(item.get(key) or "").strip():
            raise agentfs.FolderError(f"{source}: {kind} {index} needs a {key} before it can be diffed")
        ident = str(item[key])
        if ident in indexed:
            raise agentfs.FolderError(f"{source}: duplicate {kind} {ident!r}")
        indexed[ident] = item
        order.append(ident)
    return indexed, order


def _index_edges(edges: list[dict], source: str) -> tuple[dict[str, dict], list[str]]:
    indexed: dict[str, dict] = {}
    order: list[str] = []
    anonymous: dict[tuple[str, str], int] = {}
    for index, edge in enumerate(edges, start=1):
        if not isinstance(edge, dict) or edge.get("source") is None or edge.get("target") is None:
            raise agentfs.FolderError(f"{source}: route {index} needs source and target step IDs before it can be diffed")
        src, dst = str(edge.get("source")), str(edge.get("target"))
        explicit = str(edge.get("id") or "").strip()
        if explicit:
            key = f"id:{explicit}"
        else:
            pair = (src, dst)
            anonymous[pair] = anonymous.get(pair, 0) + 1
            key = f"pair:{src}->{dst}:{anonymous[pair]}"
        if key in indexed:
            raise agentfs.FolderError(f"{source}: duplicate route ID {explicit!r}")
        indexed[key] = edge
        order.append(key)
    return indexed, order


def _step_semantics(node: dict) -> dict[str, Any]:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    semantics = {"type": node.get("type"), "position": node.get("position"), **data}
    for key, value in node.items():
        if key not in ("id", "data", "type", "position"):
            semantics[f"node.{key}"] = value
    return semantics


def _edge_semantics(edge: dict) -> dict[str, Any]:
    data = edge.get("data") if isinstance(edge.get("data"), dict) else {}
    semantics = {"source": str(edge.get("source")), "target": str(edge.get("target")), **data}
    for key, value in edge.items():
        if key not in ("id", "source", "target", "data"):
            semantics[f"edge.{key}"] = value
    return semantics


def _step_name(node: dict | None, fallback: str) -> str:
    if not node:
        return fallback
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    return str(data.get("name") or fallback)


def _node_risk(node: dict | None) -> str | None:
    if node and node.get("type") in ("trigger", "webhook", "qa"):
        return RISK_REACH
    return None


def _diff_steps(before: agentfs.Agent, after: agentfs.Agent) -> dict[str, list[dict]]:
    old, _old_order = _index_nodes(before.definition.get("nodes") or [], "the git ref")
    new, new_order = _index_nodes(after.definition.get("nodes") or [], "the working folder")
    added = []
    removed = []
    changed = []
    for key in new_order:
        node = new[key]
        if key not in old:
            entry = {"id": key, "name": _step_name(node, key)}
            risk = _node_risk(node)
            if risk:
                entry["risk"] = risk
            added.append(entry)
            continue
        fields = changed_fields(_step_semantics(old[key]), _step_semantics(node))
        if fields:
            entry = {"id": key, "name": _step_name(node, key), "fields": fields}
            risk = _node_risk(node) or _node_risk(old[key])
            if risk:
                entry["risk"] = risk
            changed.append(entry)
    for key, node in old.items():
        if key not in new:
            entry = {"id": key, "name": _step_name(node, key)}
            risk = _node_risk(node)
            if risk:
                entry["risk"] = risk
            removed.append(entry)
    return {"added": added, "removed": removed, "changed": changed}


def _names(nodes: dict[str, dict]) -> dict[str, str]:
    return {key: _step_name(node, key) for key, node in nodes.items()}


def _route_entry(edge: dict, key: str, names: dict[str, str], fallback_names: dict[str, str]) -> dict:
    src, dst = str(edge.get("source")), str(edge.get("target"))
    explicit = str(edge.get("id") or "").strip()
    data = edge.get("data") if isinstance(edge.get("data"), dict) else {}
    entry = {
        "id": explicit or key.removeprefix("pair:"),
        "source": names.get(src) or fallback_names.get(src) or src,
        "target": names.get(dst) or fallback_names.get(dst) or dst,
    }
    label = str(data.get("label") or "").strip()
    if label:
        entry["label"] = label
    return entry


def _diff_routes(before: agentfs.Agent, after: agentfs.Agent) -> dict[str, list[dict]]:
    old_edges, _old_order = _index_edges(before.definition.get("edges") or [], "the git ref")
    new_edges, new_order = _index_edges(after.definition.get("edges") or [], "the working folder")
    old_nodes, _ = _index_nodes(before.definition.get("nodes") or [], "the git ref")
    new_nodes, _ = _index_nodes(after.definition.get("nodes") or [], "the working folder")
    old_names, new_names = _names(old_nodes), _names(new_nodes)
    added = []
    removed = []
    changed = []
    for key in new_order:
        edge = new_edges[key]
        if key not in old_edges:
            added.append(_route_entry(edge, key, new_names, old_names))
            continue
        fields = changed_fields(_edge_semantics(old_edges[key]), _edge_semantics(edge))
        if fields:
            entry = _route_entry(edge, key, new_names, old_names)
            entry["fields"] = fields
            changed.append(entry)
    for key, edge in old_edges.items():
        if key not in new_edges:
            removed.append(_route_entry(edge, key, old_names, new_names))
    return {"added": added, "removed": removed, "changed": changed}


def _diff_keyed(before: list[dict], after: list[dict], key: str, kind: str) -> dict[str, list[dict]]:
    old, _ = _index_named(before, key, kind, "the git ref")
    new, new_order = _index_named(after, key, kind, "the working folder")
    added = []
    removed = []
    changed = []
    for ident in new_order:
        if ident not in old:
            added.append({key: ident})
            continue
        fields = changed_fields(old[ident], new[ident])
        if fields:
            changed.append({key: ident, "fields": fields})
    for ident in old:
        if ident not in new:
            removed.append({key: ident})
    return {"added": added, "removed": removed, "changed": changed}


def compare(before: agentfs.Agent, after: agentfs.Agent) -> dict[str, dict[str, list[dict]]]:
    return {
        "steps": _diff_steps(before, after),
        "routes": _diff_routes(before, after),
        "tools": _diff_keyed(before.tools, after.tools, "name", "tool"),
        "triggers": _diff_keyed(before.triggers, after.triggers, "id", "trigger"),
    }


def _has_changes(section: dict[str, list[dict]]) -> bool:
    return any(section[key] for key in ("added", "removed", "changed"))


def has_changes(sections: dict[str, dict[str, list[dict]]]) -> bool:
    return any(_has_changes(section) for section in sections.values())


def _fields_text(fields: list[str]) -> str:
    return ", ".join(fields) + " changed"


def _step_text(item: dict) -> str:
    text = str(item["name"])
    if item.get("fields"):
        text += f" ({_fields_text(item['fields'])})"
    if item.get("risk"):
        text += f" ← {item['risk']}"
    return text


def _route_text(item: dict, changed: bool = False) -> str:
    text = f"{item['source']} → {item['target']}"
    if changed and item.get("fields"):
        return text + f" ({_fields_text(item['fields'])})"
    if item.get("label"):
        text += f" (\"{item['label']}\")"
    return text


def _plain_text(item: dict, key: str) -> str:
    text = str(item[key])
    if item.get("fields"):
        text += f" ({_fields_text(item['fields'])})"
    return text


def _section_line(label: str, section: dict[str, list[dict]], formatter, note: str | None = None) -> str | None:
    parts = [f"+ {formatter(item)}" for item in section["added"]]
    parts += [f"- {formatter(item)}" for item in section["removed"]]
    parts += [f"~ {formatter(item)}" for item in section["changed"]]
    if not parts:
        return None
    line = f"{label + ':':10}" + "   ".join(parts)
    if note:
        line += f"  ← {note}"
    return line


def human(sections: dict[str, dict[str, list[dict]]], ref: str) -> str:
    if not has_changes(sections):
        return f"no differences from {ref} in steps, prompts, routes, tools or triggers"
    lines = []
    for label, key, formatter, note in (
        ("steps", "steps", _step_text, None),
        ("routes", "routes", lambda item: _route_text(item, changed=bool(item.get("fields"))), None),
        ("tools", "tools", lambda item: _plain_text(item, "name"), RISK_TOOLS),
        ("triggers", "triggers", lambda item: _plain_text(item, "id"), RISK_REACH),
    ):
        line = _section_line(label, sections[key], formatter, note)
        if line:
            lines.append(line)
    return "\n".join(lines)


def payload(sections: dict[str, dict[str, list[dict]]], *, ref: str, rel: str) -> dict:
    return {
        "against": ref,
        "path": rel,
        "changed": has_changes(sections),
        "steps": sections["steps"],
        "routes": sections["routes"],
        "tools": {**sections["tools"], "risk": RISK_TOOLS},
        "triggers": {**sections["triggers"], "risk": RISK_REACH},
    }
