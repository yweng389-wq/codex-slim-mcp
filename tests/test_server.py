"""Unit tests for codex_slim_mcp server functions."""

from pathlib import Path
import tempfile
import unittest

from codex_slim_mcp.server import compact_tree, fold_log, handle_request, read_file_slice


class TestCodexSlimMcp(unittest.TestCase):
    def test_read_file_slice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.py"
            lines = [f"line_{i}" for i in range(1, 201)]
            p.write_text("\n".join(lines), encoding="utf-8")
            res = read_file_slice(str(p), start_line=10, end_line=15)
            self.assertEqual(res["total_lines"], 200)
            self.assertEqual(res["returned_range"], "10-15")
            self.assertIn("10: line_10", res["content"])
            self.assertNotIn("1: line_1\n", res["content"])
            self.assertGreater(res["estimated_tokens_saved"], 0)

    def test_compact_tree_skips_ignored_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "cached.pyc").write_text("x", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print(1)", encoding="utf-8")

            res = compact_tree(str(root), max_depth=2)
            self.assertNotIn("__pycache__", res["tree"])
            self.assertIn("src/", res["tree"])
            self.assertIn("app.py", res["tree"])

    def test_fold_log_collapses_repeats(self) -> None:
        lines = ["ok tick"] * 20 + ["FATAL: connection refused"] + ["retry"] * 10
        res = fold_log("\n".join(lines), max_output_lines=10)
        self.assertEqual(res["original_lines"], 31)
        self.assertIn("repeated 19 times", res["folded_log"])
        self.assertIn("repeated 9 times", res["folded_log"])
        self.assertIn("FATAL: connection refused", res["folded_log"])

    def test_jsonrpc_initialize_and_tools_list(self) -> None:
        init_resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIsNotNone(init_resp)
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "codex-slim-mcp")

        list_resp = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        self.assertIsNotNone(list_resp)
        assert list_resp is not None
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(tool_names, ["read_file_slice", "compact_tree", "fold_log"])


if __name__ == "__main__":
    unittest.main()
