# codex-slim-mcp

Zero-dependency **MCP (Model Context Protocol)** stdio server designed to reduce token and quota consumption in **Codex CLI** by returning slices instead of full files, compacting directory trees, and folding noisy logs.

## Tools

1. **`read_file_slice`**
   - Reads a specific line range (`start_line` to `end_line`) with line numbers and character limits (`max_chars`).
   - Avoids loading entire large files into context and reports estimated saved tokens.

2. **`compact_tree`**
   - Prints a clean directory tree while skipping high-noise folders (`node_modules`, `.git`, `__pycache__`, `.venv`, `dist`, `build`, etc.).

3. **`fold_log`**
   - Collapses consecutive repeated log lines and prioritizes error/warning lines with surrounding context.

## Quick Test

```bash
PYTHONPATH=src python -m unittest discover -s tests -v