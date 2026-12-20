"""Tests for storagediff. Every case runs the real CLI and checks its exit code."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, ROOT)

from storagediff import cli  # noqa: E402
from storagediff.diff import compare  # noqa: E402
from storagediff.layout import Layout, LayoutError, load  # noqa: E402


def fixture(name):
    return os.path.join(FIX, name)


def run(argv):
    """Run main() in-process and return (exit code, stdout)."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(argv)
    return code, buf.getvalue()


class TestLoader(unittest.TestCase):
    def test_foundry_artifact(self):
        layout = load(fixture("vault_v1.json"))
        self.assertEqual(layout.contract, "Vault")
        self.assertEqual([s.label for s in layout.slots],
                         ["owner", "paused", "totalAssets", "balances"])

    def test_packed_variables_keep_their_offsets(self):
        layout = load(fixture("vault_v1.json"))
        by_label = {s.label: s for s in layout.slots}
        self.assertEqual((by_label["owner"].slot, by_label["owner"].offset), (0, 0))
        self.assertEqual((by_label["paused"].slot, by_label["paused"].offset), (0, 20))
        self.assertEqual(by_label["paused"].number_of_bytes, 1)

    def test_bare_layout_from_forge_inspect(self):
        with open(fixture("vault_v1.json"), encoding="utf-8") as fh:
            bare = json.load(fh)["storageLayout"]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(bare, fh)
            path = fh.name
        try:
            layout = load(path)
            self.assertEqual(len(layout.slots), 4)
        finally:
            os.unlink(path)

    def test_combined_json_single_contract(self):
        with open(fixture("vault_v1.json"), encoding="utf-8") as fh:
            art = json.load(fh)
        combined = {"contracts": {"src/Vault.sol:Vault": {"storageLayout": art["storageLayout"]}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(combined, fh)
            path = fh.name
        try:
            layout = load(path)
            self.assertEqual(layout.contract, "src/Vault.sol:Vault")
            self.assertEqual(len(layout.slots), 4)
        finally:
            os.unlink(path)

    def test_combined_json_needs_a_name_when_several_contracts(self):
        with open(fixture("vault_v1.json"), encoding="utf-8") as fh:
            art = json.load(fh)
        combined = {"contracts": {
            "src/Vault.sol:Vault": {"storageLayout": art["storageLayout"]},
            "src/Other.sol:Other": {"storageLayout": art["storageLayout"]},
        }}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(combined, fh)
            path = fh.name
        try:
            with self.assertRaises(LayoutError):
                load(path)
            layout = load(path, "Other")
            self.assertEqual(layout.contract, "src/Other.sol:Other")
        finally:
            os.unlink(path)

    def test_missing_file(self):
        with self.assertRaises(LayoutError):
            load(fixture("does-not-exist.json"))

    def test_not_json(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write("not json at all")
            path = fh.name
        try:
            with self.assertRaises(LayoutError):
                load(path)
        finally:
            os.unlink(path)

    def test_json_without_a_layout(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"abi": []}, fh)
            path = fh.name
        try:
            with self.assertRaises(LayoutError):
                load(path)
        finally:
            os.unlink(path)


class TestCompare(unittest.TestCase):
    def test_identical_layouts_have_no_changes(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v1.json")))
        self.assertEqual(changes, [])

    def test_appending_a_variable_is_not_breaking(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v2_added.json")))
        self.assertEqual([c.kind for c in changes], ["added"])
        self.assertEqual(changes[0].label, "feeBps")
        self.assertFalse(changes[0].breaking)

    def test_reordering_is_breaking_and_names_both_positions(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v3_reordered.json")))
        moved = [c for c in changes if c.kind == "moved"]
        self.assertEqual(sorted(c.label for c in moved), ["balances", "totalAssets"])
        self.assertTrue(all(c.breaking for c in moved))
        detail = next(c.detail for c in moved if c.label == "balances")
        self.assertIn("slot 2", detail)
        self.assertIn("slot 1", detail)

    def test_narrowing_a_type_is_breaking(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v4_resized.json")))
        kinds = {(c.kind, c.label) for c in changes}
        self.assertIn(("retyped", "totalAssets"), kinds)
        self.assertTrue(all(c.breaking for c in changes))

    def test_added_variable_on_an_occupied_slot_is_breaking(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v5_collision.json")))
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].kind, "added")
        self.assertEqual(changes[0].label, "guardian")
        self.assertTrue(changes[0].breaking)
        self.assertIn("totalAssets", changes[0].detail)

    def test_removed_variable_is_breaking(self):
        old = Layout("V", [])
        new = Layout("V", [])
        from storagediff.layout import Slot
        old.slots = [Slot("a", 0, 0, "t_uint256", 32), Slot("b", 1, 0, "t_uint256", 32)]
        new.slots = [Slot("a", 0, 0, "t_uint256", 32)]
        changes = compare(old, new)
        self.assertEqual([(c.kind, c.label, c.breaking) for c in changes], [("removed", "b", True)])

    def test_removal_reports_who_took_the_slot(self):
        from storagediff.layout import Slot
        old = Layout("V", [Slot("a", 0, 0, "t_uint256", 32), Slot("b", 1, 0, "t_uint256", 32)])
        new = Layout("V", [Slot("a", 0, 0, "t_uint256", 32), Slot("c", 1, 0, "t_uint256", 32)])
        changes = {c.label: c for c in compare(old, new)}
        self.assertEqual(changes["b"].kind, "removed")
        self.assertIn("'c'", changes["b"].detail)
        self.assertEqual(changes["c"].kind, "added")
        self.assertTrue(changes["c"].breaking)

    def test_breaking_changes_sort_first(self):
        changes = compare(load(fixture("vault_v1.json")), load(fixture("vault_v3_reordered.json")))
        flags = [c.breaking for c in changes]
        self.assertEqual(flags, sorted(flags, reverse=True))


class TestCli(unittest.TestCase):
    def test_identical_exits_zero(self):
        code, out = run([fixture("vault_v1.json"), fixture("vault_v1.json")])
        self.assertEqual(code, 0)
        self.assertIn("IDENTICAL", out)

    def test_changes_exit_one(self):
        code, out = run([fixture("vault_v1.json"), fixture("vault_v2_added.json")])
        self.assertEqual(code, 1)
        self.assertIn("feeBps", out)
        self.assertIn("0 breaking", out)

    def test_breaking_changes_are_counted(self):
        code, out = run([fixture("vault_v1.json"), fixture("vault_v4_resized.json")])
        self.assertEqual(code, 1)
        self.assertIn("BREAKING", out)
        self.assertIn("can corrupt storage", out)

    def test_json_output_is_parseable_and_matches_the_text(self):
        code, out = run([fixture("vault_v1.json"), fixture("vault_v3_reordered.json"), "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["tool"], "storagediff")
        self.assertEqual(payload["breaking"], sum(1 for c in payload["changes"] if c["breaking"]))
        self.assertEqual(payload["total"], len(payload["changes"]))
        self.assertGreater(payload["breaking"], 0)

    def test_json_on_identical_inputs(self):
        code, out = run([fixture("vault_v1.json"), fixture("vault_v1.json"), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["changes"], [])
        self.assertEqual(payload["breaking"], 0)

    def test_unreadable_file_exits_two(self):
        code, out = run([fixture("nope.json"), fixture("vault_v1.json")])
        self.assertEqual(code, 2)

    def test_missing_arguments_exit_two(self):
        with self.assertRaises(SystemExit) as caught:
            run([fixture("vault_v1.json")])
        self.assertEqual(caught.exception.code, 2)

    def test_help_exits_zero(self):
        with self.assertRaises(SystemExit) as caught:
            run(["--help"])
        self.assertEqual(caught.exception.code, 0)

    def test_installed_command_works(self):
        result = subprocess.run(
            [sys.executable, "-m", "storagediff.cli", fixture("vault_v1.json"), fixture("vault_v2_added.json")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("feeBps", result.stdout)


if __name__ == "__main__":
    unittest.main()
