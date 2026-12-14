# antigravity-slim-mcp

A zero-dependency Python MCP (`stdio`) server that reduces unnecessary context and token usage by trimming file slices, compacting directory trees, and folding verbose logs.

## Tools

- `read_file_slice`: Reads a bounded line range (`start_line`, `max_lines`) with line numbers and total line count instead of loading full files.
- `compact_tree`: Prints a clean directory tree while skipping build, cache, and dependency directories.
- `fold_log`: Collapses consecutive duplicate log lines and highlights errors/warnings alongside recent tail lines.

## Run Tests

```powershell
$env:PYTHONPATH = "$PWD\src"
C:\v7.2\python.exe -m unittest discover -s tests -v