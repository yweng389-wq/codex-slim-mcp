"""Zero-dependency stdio MCP server for reducing token consumption in Codex CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "codex-slim-mcp"
SERVER_VERSION = "0.1.0"

DEFAULT_IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "dist",
    "build",
    ".next",
    ".nuxt",
    "target",
}


def read_file_slice(
    file_path: str,
    start_line: int = 1,
    end_line: int = 120,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Read a specific line range from a text file to avoid full-file context bloat."""
    target = Path(file_path).expanduser().resolve()
    if not target.exists() or not target.is_file():
        return {"error": f"File not found: {file_path}"}

    if start_line < 1:
        start_line = 1
    if end_line < start_line:
        end_line = start_line

    raw_text = target.read_text(encoding="utf-8", errors="replace")
    all_lines = raw_text.splitlines()
    total_lines = len(all_lines)

    actual_start = min(start_line, max(total_lines, 1))
    actual_end = min(end_line, total_lines)

    selected = all_lines[actual_start - 1 : actual_end] if total_lines > 0 else []
    numbered_lines = [
        f"{idx}: {line}" for idx, line in enumerate(selected, start=actual_start)
    ]
    output_text = "\n".join(numbered_lines)

    truncated_by_chars = False
    if len(output_text) > max_chars:
        output_text = output_text[:max_chars] + "\n... [truncated by max_chars]"
        truncated_by_chars = True

    saved_chars = max(len(raw_text) - len(output_text), 0)
    est_tokens_saved = saved_chars // 4

    return {
        "file": str(target),
        "total_lines": total_lines,
        "returned_range": f"{actual_start}-{actual_end}" if total_lines > 0 else "0-0",
        "truncated_by_chars": truncated_by_chars,
        "estimated_tokens_saved": est_tokens_saved,
        "content": output_text,
    }


def compact_tree(
    root_path: str = ".",
    max_depth: int = 3,
    max_entries: int = 150,
    extra_ignore: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a compact directory tree while skipping noisy build and dependency folders."""
    root = Path(root_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return {"error": f"Directory not found: {root_path}"}

    ignore_set = set(DEFAULT_IGNORE_DIRS)
    if extra_ignore:
        ignore_set.update(extra_ignore)

    lines: list[str] = [f"{root.name}/"]
    entry_count = 0
    truncated = False

    def walk(current: Path, depth: int, prefix: str) -> None:
        nonlocal entry_count, truncated
        if depth > max_depth or truncated:
            return

        try:
            children = sorted(
                current.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except OSError:
            return

        filtered: list[Path] = []
        for child in children:
            if child.is_dir() and child.name in ignore_set:
                continue
            filtered.append(child)

        for idx, child in enumerate(filtered):
            if entry_count >= max_entries:
                truncated = True
                lines.append(f"{prefix}... [truncated after {max_entries} entries]")
                return

            is_last = idx == len(filtered) - 1
            connector = "└── " if is_last else "├── "
            entry_count += 1

            if child.is_dir():
                lines.append(f"{prefix}{connector}{child.name}/")
                next_prefix = prefix + ("    " if is_last else "│   ")
                walk(child, depth + 1, next_prefix)
            else:
                lines.append(f"{prefix}{connector}{child.name}")

    walk(root, 1, "")
    tree_text = "\n".join(lines)

    return {
        "root": str(root),
        "max_depth": max_depth,
        "entries_shown": entry_count,
        "truncated": truncated,
        "tree": tree_text,
    }


def fold_log(
    log_text: str,
    context_lines: int = 3,
    max_output_lines: int = 120,
) -> dict[str, Any]:
    """Fold consecutive duplicate lines and keep error-focused lines to shrink log tokens."""
    raw_lines = log_text.splitlines()
    if not raw_lines:
        return {
            "original_lines": 0,
            "output_lines": 0,
            "estimated_tokens_saved": 0,
            "folded_log": "",
        }

    deduped: list[str] = []
    prev_line: str | None = None
    repeat_count = 0

    def flush_repeats() -> None:
        nonlocal repeat_count
        if repeat_count > 1:
            deduped.append(f"... [repeated {repeat_count} times] ...")
        repeat_count = 0

    for line in raw_lines:
        stripped = line.strip()
        if prev_line is not None and stripped == prev_line.strip():
            repeat_count += 1
        else:
            flush_repeats()
            deduped.append(line)
            prev_line = line
    flush_repeats()

    if len(deduped) <= max_output_lines:
        folded = "\n".join(deduped)
        saved_chars = max(len(log_text) - len(folded), 0)
        return {
            "original_lines": len(raw_lines),
            "output_lines": len(deduped),
            "estimated_tokens_saved": saved_chars // 4,
            "folded_log": folded,
        }

    keywords = ("error", "err", "exception", "traceback", "fail", "fatal", "warn", "panic")
    keep_indices: set[int] = set()

    for i in range(min(5, len(deduped))):
        keep_indices.add(i)
    for i in range(max(0, len(deduped) - 8), len(deduped)):
        keep_indices.add(i)

    for i, line in enumerate(deduped):
        lower = line.lower()
        if any(k in lower for k in keywords):
            start = max(0, i - context_lines)
            end = min(len(deduped), i + context_lines + 1)
            for j in range(start, end):
                keep_indices.add(j)

    sorted_indices = sorted(keep_indices)
    output_lines: list[str] = []
    last_idx = -1
    for idx in sorted_indices:
        if len(output_lines) >= max_output_lines:
            output_lines.append("... [folded remaining lines to save tokens] ...")
            break
        if last_idx != -1 and idx > last_idx + 1:
            output_lines.append(f"... [skipped {idx - last_idx - 1} lines] ...")
        output_lines.append(deduped[idx])
        last_idx = idx

    folded_text = "\n".join(output_lines)
    saved_chars = max(len(log_text) - len(folded_text), 0)

    return {
        "original_lines": len(raw_lines),
        "output_lines": len(output_lines),
        "estimated_tokens_saved": saved_chars // 4,
        "folded_log": folded_text,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "read_file_slice",
        "description": "Read a specific line range from a file with line numbers to avoid loading entire files into context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Path to target file"},
                "start_line": {"type": "integer", "description": "1-based start line", "default": 1},
                "end_line": {"type": "integer", "description": "1-based end line", "default": 120},
                "max_chars": {"type": "integer", "description": "Max returned characters", "default": 12000},
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "compact_tree",
        "description": "List a compact project directory tree while ignoring build artifacts and dependency folders.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root_path": {"type": "string", "description": "Root directory path", "default": "."},
                "max_depth": {"type": "integer", "description": "Maximum folder depth", "default": 3},
                "max_entries": {"type": "integer", "description": "Maximum entries to output", "default": 150},
                "extra_ignore": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Additional directory names to ignore",
                },
            },
        },
    },
    {
        "name": "fold_log",
        "description": "Collapse repeated lines and keep error/warning lines with context to cut log token cost.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_text": {"type": "string", "description": "Raw log or stack trace text"},
                "context_lines": {"type": "integer", "description": "Lines around matched errors", "default": 3},
                "max_output_lines": {"type": "integer", "description": "Maximum output lines", "default": 120},
            },
            "required": ["log_text"],
        },
    },
]


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle a single JSON-RPC 2.0 message. Notifications return None."""
    msg_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}

        try:
            if tool_name == "read_file_slice":
                result_obj = read_file_slice(
                    file_path=str(arguments.get("file_path", "")),
                    start_line=int(arguments.get("start_line", 1)),
                    end_line=int(arguments.get("end_line", 120)),
                    max_chars=int(arguments.get("max_chars", 12000)),
                )
            elif tool_name == "compact_tree":
                extra_ignore = arguments.get("extra_ignore")
                if extra_ignore is not None and not isinstance(extra_ignore, list):
                    extra_ignore = None
                result_obj = compact_tree(
                    root_path=str(arguments.get("root_path", ".")),
                    max_depth=int(arguments.get("max_depth", 3)),
                    max_entries=int(arguments.get("max_entries", 150)),
                    extra_ignore=extra_ignore,
                )
            elif tool_name == "fold_log":
                result_obj = fold_log(
                    log_text=str(arguments.get("log_text", "")),
                    context_lines=int(arguments.get("context_lines", 3)),
                    max_output_lines=int(arguments.get("max_output_lines", 120)),
                )
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}],
                    },
                }

            is_err = isinstance(result_obj, dict) and "error" in result_obj
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "isError": is_err,
                    "content": [
                        {"type": "text", "text": json.dumps(result_obj, ensure_ascii=False, indent=2)}
                    ],
                },
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"Tool execution error: {exc}"}],
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    """Run stdio JSON-RPC server loop."""
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        if isinstance(msg, dict):
            resp = handle_request(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()