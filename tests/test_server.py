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
    def test_read_file_slice_with_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.py"
            p.write_text("\n".join(f"line_{i}" for i in range(1, 11)), encoding="utf-8")
            out = read_file_slice(str(p), start_line=3, max_lines=4)
            self.assertIn("lines 3-6 of 10", out)
            self.assertIn("3: line_3", out)
            self.assertIn("6: line_6", out)
            self.assertNotIn("7: line_7", out)

    def test_compact_tree_skips_ignored_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "__pycache__").mkdir()
            (root / "node_modules").mkdir()
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')", encoding="utf-8")
            out = compact_tree(str(root), max_depth=3)
            self.assertIn("src/", out)
            self.assertIn("app.py", out)
            self.assertNotIn("__pycache__", out)
            self.assertNotIn("node_modules", out)

    def test_fold_log_dedups_and_keeps_errors(self):
        sample_log = "\n".join(
            ["Compiling module..."] * 20
            + ["ValueError: invalid port number"]
            + ["Waiting for worker..."] * 10
        )
        out = fold_log(sample_log, keep_tail=5)
        self.assertIn("(x20)", out)
        self.assertIn("ValueError: invalid port number", out)
        self.assertIn("(x10)", out)

    def test_jsonrpc_initialize_and_tool_call(self):
        init_res = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_res["id"], 1)
        self.assertIn("serverInfo", init_res["result"])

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