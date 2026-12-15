from __future__ import annotations

import json
import re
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

_TS_PREFIX_RE = re.compile(
    r"^\s*(?:\[?\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?\]?|\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s*[-|:]?\s*"
)


def _normalize_log_key(line: str, strip_timestamps: bool) -> str:
    cleaned = line.rstrip()
    if strip_timestamps:
        cleaned = _TS_PREFIX_RE.sub("", cleaned)
    return cleaned


def read_file_slice(
    path: str,
    start_line: int = 1,
    max_lines: int = 120,
    pattern: str | None = None,
    context_lines: int = 15,
) -> str:
    target = Path(path)
    if not target.exists() or not target.is_file():
        return f"[Error] File not found: {path}"

    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    limit = max(1, min(int(max_lines), 500))

    if pattern:
        ctx = max(1, min(int(context_lines), 100))
        match_idx = next(
            (i for i, l in enumerate(lines) if pattern.lower() in l.lower()),
            None,
        )
        if match_idx is None:
            return f"[{target.as_posix()} | total {total} lines] Pattern not found: {pattern}"
        start_idx = max(0, match_idx - ctx)
        end_idx = min(total, max(match_idx + ctx + 1, start_idx + min(limit, ctx * 2 + 1)))
        sliced = lines[start_idx:end_idx]
        numbered = [f"{start_idx + i + 1}: {line}" for i, line in enumerate(sliced)]
        header = (
            f"[{target.as_posix()} | match '{pattern}' at L{match_idx + 1}, "
            f"lines {start_idx + 1}-{end_idx} of {total}]"
        )
        return header + ("\n" + "\n".join(numbered) if numbered else "\n(empty slice)")

    start_idx = max(1, int(start_line)) - 1
    sliced = lines[start_idx : start_idx + limit]
    numbered = [f"{start_idx + i + 1}: {line}" for i, line in enumerate(sliced)]
    end_line = min(total, start_idx + len(sliced))
    header = f"[{target.as_posix()} | lines {start_idx + 1}-{end_line} of {total}]"
    return header + ("\n" + "\n".join(numbered) if numbered else "\n(empty slice)")


def compact_tree(
    root_path: str = ".",
    max_depth: int = 3,
    max_entries: int = 120,
    include_exts: list[str] | None = None,
) -> str:
    root = Path(root_path)
    if not root.exists() or not root.is_dir():
        return f"[Error] Directory not found: {root_path}"

    depth_limit = max(1, min(int(max_depth), 8))
    entry_limit = max(10, min(int(max_entries), 500))
    allowed_exts = {
        e.lower() if e.startswith(".") else f".{e.lower()}"
        for e in (include_exts or [])
        if e.strip()
    }

    output: list[str] = [f"{root.resolve().name}/"]
    file_count = 0
    dir_count = 0
    entry_count = 0
    truncated = False

    def walk(current: Path, depth: int) -> None:
        nonlocal file_count, dir_count, entry_count, truncated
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
            is_dir = child.is_dir()
            if not is_dir and allowed_exts and child.suffix.lower() not in allowed_exts:
                continue
            if entry_count >= entry_limit:
                truncated = True
                return
            indent = "  " * depth
            suffix = "/" if is_dir else ""
            output.append(f"{indent}{child.name}{suffix}")
            entry_count += 1
            if is_dir:
                dir_count += 1
                walk(child, depth + 1)
            else:
                file_count += 1

    walk(root, 1)
    status = "truncated" if truncated else "complete"
    output.append(f"[Summary: {file_count} files, {dir_count} dirs, {status}]")
    return "\n".join(output)


def _merge_line_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not ranges:
        return []
    ordered = sorted(ranges)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e + 1:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))
    return merged


def fold_log(
    text: str,
    keep_tail: int = 30,
    max_output_lines: int = 120,
    context_lines: int = 2,
    strip_timestamps: bool = True,
) -> str:
    raw_lines = text.splitlines()
    if not raw_lines:
        return "(empty log)"

    deduped: list[tuple[str, str, int]] = []
    for line in raw_lines:
        raw_stripped = line.rstrip()
        key = _normalize_log_key(raw_stripped, strip_timestamps=strip_timestamps)
        if deduped and deduped[-1][0] == key:
            prev_key, prev_sample, prev_count = deduped[-1]
            deduped[-1] = (prev_key, prev_sample, prev_count + 1)
        else:
            deduped.append((key, raw_stripped, 1))

    collapsed = [
        f"{sample} (x{cnt})" if cnt > 1 else sample for _, sample, cnt in deduped
    ]

    keywords = ("error", "exception", "traceback", "failed", "fatal", "panic", "warn")
    ctx = max(0, min(int(context_lines), 10))
    hit_ranges: list[tuple[int, int]] = []
    for idx, line in enumerate(collapsed):
        low = line.lower()
        if any(k in low for k in keywords):
            hit_ranges.append((max(0, idx - ctx), min(len(collapsed), idx + ctx + 1)))

    merged_ranges = _merge_line_ranges(hit_ranges)
    tail_count = max(5, min(int(keep_tail), 200))
    budget = max(20, min(int(max_output_lines), 400))

    sections: list[str] = [
        f"[Log folded: {len(raw_lines)} raw lines -> {len(collapsed)} unique runs]"
    ]

    if merged_ranges:
        sections.append("--- Key Errors / Warnings (with context) ---")
        added = 0
        max_hl = max(6, budget // 2)
        for start, end in merged_ranges:
            for idx in range(start, end):
                if added >= max_hl:
                    break
                sections.append(f"L{idx + 1}: {collapsed[idx]}")
                added += 1
            if added >= max_hl:
                sections.append("... (additional error context trimmed)")
                break

    tail_lines = collapsed[-tail_count:]
    sections.append(f"--- Tail ({len(tail_lines)} lines) ---")
    remaining = max(5, budget - len(sections))
    start_tail_idx = max(0, len(collapsed) - len(tail_lines))
    for offset, line in enumerate(tail_lines[-remaining:]):
        actual_line_no = start_tail_idx + max(0, len(tail_lines) - remaining) + offset + 1
        sections.append(f"L{actual_line_no}: {line}")

    return "\n".join(sections)


TOOLS: list[dict[str, Any]] = [
    {
        "name": "read_file_slice",
        "description": "Read a specific line range or locate a pattern/symbol in a text file without loading the entire file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Target file path"},
                "start_line": {"type": "integer", "default": 1, "description": "1-based start line"},
                "max_lines": {"type": "integer", "default": 120, "description": "Max lines to return (1-500)"},
                "pattern": {"type": "string", "description": "Optional text/symbol substring to locate"},
                "context_lines": {"type": "integer", "default": 15, "description": "Context lines around pattern match"},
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
                "include_exts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional file extensions filter, e.g. ['.py', '.json']",
                },
            },
        },
    },
    {
        "name": "fold_log",
        "description": "Deduplicate repeated lines (optionally ignoring timestamps) and keep error context plus recent tail lines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Raw log or terminal output"},
                "keep_tail": {"type": "integer", "default": 30, "description": "Number of tail lines to keep"},
                "max_output_lines": {"type": "integer", "default": 120, "description": "Max total output lines"},
                "context_lines": {"type": "integer", "default": 2, "description": "Context lines around errors/warnings"},
                "strip_timestamps": {"type": "boolean", "default": True, "description": "Ignore leading timestamps when deduplicating"},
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
                "serverInfo": {"name": "antigravity-slim-mcp", "version": "0.2.0"},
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
                    pattern=args.get("pattern"),
                    context_lines=args.get("context_lines", 15),
                )
            elif name == "compact_tree":
                text = compact_tree(
                    root_path=args.get("root_path", "."),
                    max_depth=args.get("max_depth", 3),
                    max_entries=args.get("max_entries", 120),
                    include_exts=args.get("include_exts"),
                )
            elif name == "fold_log":
                text = fold_log(
                    text=args["text"],
                    keep_tail=args.get("keep_tail", 30),
                    max_output_lines=args.get("max_output_lines", 120),
                    context_lines=args.get("context_lines", 2),
                    strip_timestamps=args.get("strip_timestamps", True),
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