from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
}


def read_file_slice(path: str, start_line: int = 1, max_lines: int = 120) -> str:
    target = Path(path)
    if not target.exists() or not target.is_file():
        return f"[Error] File not found: {path}"

    start_idx = max(1, int(start_line)) - 1
    limit = max(1, min(int(max_lines), 500))

    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    sliced = lines[start_idx : start_idx + limit]

    numbered = [f"{start_idx + i + 1}: {line}" for i, line in enumerate(sliced)]
    end_line = min(total, start_idx + len(sliced))
    header = f"[{target.as_posix()} | lines {start_idx + 1}-{end_line} of {total}]"
    return header + ("\n" + "\n".join(numbered) if numbered else "\n(empty slice)")


def compact_tree(root_path: str = ".", max_depth: int = 3, max_entries: int = 120) -> str:
    root = Path(root_path)
    if not root.exists() or not root.is_dir():
        return f"[Error] Directory not found: {root_path}"

    depth_limit = max(1, min(int(max_depth), 8))
    entry_limit = max(10, min(int(max_entries), 500))
    output: list[str] = [f"{root.resolve().name}/"]
    count = 0
    truncated = False

    def walk(current: Path, depth: int) -> None:
        nonlocal count, truncated
        if depth > depth_limit or truncated:
            return
        try:
            children = sorted(
                current.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except OSError:
            return

        for child in children:
            if child.name in SKIP_DIRS:
                continue
            if count >= entry_limit:
                truncated = True
                return
            indent = "  " * depth
            suffix = "/" if child.is_dir() else ""
            output.append(f"{indent}{child.name}{suffix}")
            count += 1
            if child.is_dir():
                walk(child, depth + 1)

    walk(root, 1)
    if truncated:
        output.append(f"... (truncated at {entry_limit} entries)")
    return "\n".join(output)


def fold_log(text: str, keep_tail: int = 40, max_output_lines: int = 120) -> str:
    raw_lines = text.splitlines()
    if not raw_lines:
        return "(empty log)"

    deduped: list[tuple[str, int]] = []
    for line in raw_lines:
        stripped = line.rstrip()
        if deduped and deduped[-1][0] == stripped:
            prev_text, prev_count = deduped[-1]
            deduped[-1] = (prev_text, prev_count + 1)
        else:
            deduped.append((stripped, 1))

    collapsed = [f"{msg} (x{cnt})" if cnt > 1 else msg for msg, cnt in deduped]

    keywords = ("error", "exception", "traceback", "failed", "fatal", "panic", "warn")
    highlights: list[str] = []
    for idx, line in enumerate(collapsed):
        low = line.lower()
        if any(k in low for k in keywords):
            highlights.append(f"L{idx + 1}: {line}")

    tail_count = max(5, min(int(keep_tail), 200))
    tail_lines = collapsed[-tail_count:]

    budget = max(20, min(int(max_output_lines), 400))
    sections: list[str] = [
        f"[Log folded: {len(raw_lines)} raw lines -> {len(collapsed)} unique runs]"
    ]

    if highlights:
        max_hl = max(5, budget // 2)
        sections.append("--- Key Errors / Warnings ---")
        sections.extend(highlights[:max_hl])
        if len(highlights) > max_hl:
            sections.append(f"... ({len(highlights) - max_hl} more error/warning lines omitted)")

    sections.append(f"--- Tail ({len(tail_lines)} lines) ---")
    remaining = max(5, budget - len(sections))
    sections.extend(tail_lines[-remaining:])
    return "\n".join(sections)


TOOLS: list[dict[str, Any]] = [
    {
        "name": "read_file_slice",
        "description": "Read a specific line range of a text file with line numbers instead of loading the entire file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path"},
                "start_line": {"type": "integer", "default": 1, "description": "1-based start line"},
                "max_lines": {"type": "integer", "default": 120, "description": "Max lines to return (1-500)"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "compact_tree",
        "description": "List a compact project directory tree while skipping cache, build, and dependency folders.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root_path": {"type": "string", "default": ".", "description": "Root directory"},
                "max_depth": {"type": "integer", "default": 3, "description": "Max folder depth (1-8)"},
                "max_entries": {"type": "integer", "default": 120, "description": "Max entries to list"},
            },
        },
    },
    {
        "name": "fold_log",
        "description": "Deduplicate repeated lines and keep key errors plus recent tail lines from verbose logs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Raw log or terminal output"},
                "keep_tail": {"type": "integer", "default": 40, "description": "Number of tail lines to keep"},
                "max_output_lines": {"type": "integer", "default": 120, "description": "Max total output lines"},
            },
            "required": ["text"],
        },
    },
]


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")

    if msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "antigravity-slim-mcp", "version": "0.1.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}

        try:
            if name == "read_file_slice":
                text = read_file_slice(
                    path=args["path"],
                    start_line=args.get("start_line", 1),
                    max_lines=args.get("max_lines", 120),
                )
            elif name == "compact_tree":
                text = compact_tree(
                    root_path=args.get("root_path", "."),
                    max_depth=args.get("max_depth", 3),
                    max_entries=args.get("max_entries", 120),
                )
            elif name == "fold_log":
                text = fold_log(
                    text=args["text"],
                    keep_tail=args.get("keep_tail", 40),
                    max_output_lines=args.get("max_output_lines", 120),
                )
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }

            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": [{"type": "text", "text": text}]},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"[Tool error] {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        response = handle_request(payload)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()