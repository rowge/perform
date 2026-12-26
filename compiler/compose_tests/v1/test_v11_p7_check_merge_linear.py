"""Regression for merging a small change into a large shared name trie."""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "reader"))
import check  # noqa: E402


class MergeNamesTests(unittest.TestCase):
    def test_shared_names_do_not_get_scanned(self):
        base = check.FlowState()
        for i in range(1000):
            base.names[f"name_{i}"] = check.Binding(slot=i + 1, decl_line=i + 1)
        left, right = base.clone(), base.clone()
        left.names["fresh"] = check.Binding(slot=1001, decl_line=1001)
        right.names["fresh"] = check.Binding(slot=1002, decl_line=1002)
        left.names["name_42"] = check.Binding(slot=43, decl_line=43,
                                                kinds=frozenset({"text", "number"}))
        del right.names["name_99"]

        visited = 0
        original_iter = check.Names.__iter__

        def counted_iter(names):
            nonlocal visited
            for name in original_iter(names):
                visited += 1
                yield name

        slots = check.SlotAllocator()
        with mock.patch.object(check.Names, "__iter__", counted_iter):
            merged = check._merge_states([left, right], slots)
        self.assertLess(visited, 20)
        self.assertIsInstance(merged.names, check.Names)
        self.assertEqual(len(merged.names), 1000)
        self.assertNotIn("name_99", merged.names)
        self.assertEqual(merged.names["name_42"].kinds, frozenset({"text", "number"}))
        self.assertEqual(merged.names["fresh"].slot, 1001)
        self.assertEqual(slots.resolve(1002), 1001)
        self.assertEqual(base.names["name_42"].kinds, frozenset({"text"}))


if __name__ == "__main__":
    unittest.main()
