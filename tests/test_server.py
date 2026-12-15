import tempfile
import unittest
from pathlib import Path

from antigravity_slim_mcp.server import (
    compact_tree,
    fold_log,
    handle_request,
    read_file_slice,
)


class SlimMcpTests(unittest.TestCase):
    def test_read_file_slice_with_line_numbers_and_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.py"
            content = "\n".join(
                [f"line_{i}" if i != 7 else "def target_func():" for i in range(1, 16)]
            )
            p.write_text(content, encoding="utf-8")

            sliced = read_file_slice(str(p), start_line=3, max_lines=4)
            self.assertIn("lines 3-6 of 15", sliced)
            self.assertIn("3: line_3", sliced)
            self.assertIn("6: line_6", sliced)

            located = read_file_slice(str(p), pattern="target_func", context_lines=2)
            self.assertIn("match 'target_func' at L7", located)
            self.assertIn("7: def target_func():", located)
            self.assertIn("5: line_5", located)

    def test_compact_tree_skips_ignored_dirs_and_filters_exts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "__pycache__").mkdir()
            (root / "node_modules").mkdir()
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')", encoding="utf-8")
            (root / "src" / "notes.txt").write_text("hello", encoding="utf-8")

            out = compact_tree(str(root), max_depth=3, include_exts=[".py"])
            self.assertIn("src/", out)
            self.assertIn("app.py", out)
            self.assertNotIn("notes.txt", out)
            self.assertNotIn("__pycache__", out)
            self.assertIn("[Summary: 1 files, 1 dirs, complete]", out)

    def test_fold_log_dedups_timestamps_and_keeps_error_context(self):
        sample_log = "\n".join(
            [
                "2026-12-15 03:00:01 INFO polling worker",
                "2026-12-15 03:00:02 INFO polling worker",
                "2026-12-15 03:00:03 INFO polling worker",
                "before error line",
                "Error: connection refused",
                "after error line",
                "done",
            ]
        )
        out = fold_log(sample_log, keep_tail=3, context_lines=1)
        self.assertIn("(x3)", out)
        self.assertIn("before error line", out)
        self.assertIn("Error: connection refused", out)
        self.assertIn("after error line", out)

    def test_jsonrpc_initialize_and_tool_call(self):
        init_res = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_res["id"], 1)
        self.assertEqual(init_res["result"]["serverInfo"]["version"], "0.2.0")

        call_res = handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "fold_log", "arguments": {"text": "ok\nok\nError: boom"}},
            }
        )
        content = call_res["result"]["content"][0]["text"]
        self.assertIn("(x2)", content)
        self.assertIn("Error: boom", content)


if __name__ == "__main__":
    unittest.main()