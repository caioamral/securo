"""The before/after QA tool: the diff finds what moved, the world stays still, the invariants bite."""
import importlib.util
import json
import sys
from pathlib import Path

from tests.qa_support import invariants

BACKEND = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("qa_diff", BACKEND / "scripts" / "qa_diff.py")
assert _spec is not None and _spec.loader is not None
qa_diff = importlib.util.module_from_spec(_spec)
sys.modules["qa_diff"] = qa_diff  # dataclasses look the module up by name
_spec.loader.exec_module(qa_diff)


def snap(body, status=200, invariants_=None):
    return {"meta": {"scenario": "t", "today": "2026-04-28", "label": "x"}, "reads": {"r": {"status": status, "body": body}}, "invariants": invariants_ or []}


def test_equal_snapshots_have_no_changes():
    body = {"total": "10.00", "items": [{"name": "a", "amount": "1.00"}]}
    assert qa_diff.diff_snapshots(snap(body), snap(body)) == []


def test_numbers_are_compared_as_numbers_not_text():
    assert qa_diff.diff_snapshots(snap({"v": "10.0"}), snap({"v": 10})) == []
    [change] = qa_diff.diff_snapshots(snap({"v": "10.00"}), snap({"v": "12.50"}))
    assert qa_diff.delta(change) == ("+2.5", "+25.00%")


def test_list_items_are_matched_by_name_not_position():
    before = {"items": [{"name": "a", "v": "1"}, {"name": "b", "v": "2"}]}
    after = {"items": [{"name": "b", "v": "2"}, {"name": "a", "v": "1"}, {"name": "c", "v": "3"}]}
    changes = qa_diff.diff_snapshots(snap(before), snap(after))
    assert [(c.kind, c.path) for c in changes] == [("added", ".items[c]".lstrip("."))]


def test_removed_field_and_status_change_are_reported():
    changes = qa_diff.diff_snapshots(snap({"a": 1, "b": 2}), snap({"a": 1}, status=500))
    assert {(c.kind, c.path) for c in changes} == {("removed", "b"), ("status", "status")}


def test_exit_code_needs_every_difference_explained(tmp_path):
    before, after = tmp_path / "a.json", tmp_path / "b.json"
    before.write_text(json.dumps(snap({"v": "1"})))
    after.write_text(json.dumps(snap({"v": "2"})))
    assert qa_diff.main([str(before), str(after)]) == 1
    assert qa_diff.main([str(before), str(after), "--allow", "r:v"]) == 0


def test_a_failed_invariant_fails_the_run_even_without_differences(tmp_path):
    path = tmp_path / "a.json"
    path.write_text(json.dumps(snap({"v": "1"}, invariants_=[{"name": "x", "ok": False, "detail": "d"}])))
    assert qa_diff.main([str(path), str(path)]) == 1


def test_invariant_catches_a_net_that_is_not_income_minus_expense():
    reads = {"transactions": {"status": 200, "body": {"items": [], "total": 0, "limit": 50, "summary": {"income": 10, "expense": 4, "net": 7, "currency": "BRL"}}}}
    results = {r["name"]: r for r in invariants.check(reads)}
    assert not results["transactions: net = income - expense"]["ok"]


def test_invariant_catches_cash_that_is_not_the_sum_of_accounts():
    reads = {
        "dashboard.summary": {"status": 200, "body": {"cash_balance": {"BRL": 100.0}}},
        "accounts": {"status": 200, "body": [{"type": "checking", "currency": "BRL", "current_balance": 90.0}]},
    }
    results = {r["name"]: r for r in invariants.check(reads)}
    assert not results["dashboard cash balance = sum of cash accounts' balances"]["ok"]


def test_snapshot_of_the_same_code_is_identical(tmp_path):
    import subprocess
    import sys

    outs = []
    for n in (1, 2):
        out = tmp_path / f"s{n}.json"
        result = subprocess.run(
            [sys.executable, str(BACKEND / "scripts" / "qa_snapshot.py"), "--scenario", "edge", "--out", str(out), "--label", "same"],
            cwd=BACKEND, capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        outs.append(out.read_text())
    assert outs[0] == outs[1]
    assert all(item["ok"] for item in json.loads(outs[0])["invariants"])
