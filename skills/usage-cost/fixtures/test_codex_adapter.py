"""Codex rollout invariants, with hand-derived disjoint token totals.

The three on-disk slices retain the shape inspected in a local CLI rollout;
models, timestamps, ordinals, counters and meter values are replaced. They carry
no session identity, cwd, prompt, message content or other private metadata.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

import pytest

SKILL_ROOT = Path(os.environ.get("SKILL_ROOT", Path(__file__).resolve().parents[1]))
SCRIPTS = SKILL_ROOT / "scripts"
DATA = SKILL_ROOT / "fixtures" / "data"
sys.path.insert(0, str(SCRIPTS))
import runtime_adapters as adapters
import usage_cost

PYTHON = os.environ.get("SKILL_CLEAN_PYTHON", sys.executable)


def run(root: Path, *args: str):
    return subprocess.run(
        [PYTHON, str(SCRIPTS / "usage_cost.py"), "--runtime", "codex",
         "--data-root", str(root), "--tz", "UTC", *args],
        capture_output=True, text=True, check=False,
    )


def report(case: str, *args: str):
    proc = run(DATA / "codex" / case, "--format", "json", *args)
    assert proc.returncode == 3, proc.stderr  # legacy models/unknown tiers are unpriced
    return json.loads(proc.stdout)


def test_repeated_per_turn_records_do_not_add_usage():
    payload = report("repeated")
    # Final 1500 input contains 350 read + 150 write. Output 300 includes
    # reasoning 180. Disjoint total = 1000 + 350 + 150 + 300 = 1800.
    assert payload["models"][0]["tokens"] == {
        "input": 1000, "cache_read": 350, "cache_write_5m": 150,
        "cache_write_1h": 0, "output": 300, "total": 1800,
    }
    assert payload["totals"]["requests"] == 2
    assert payload["collection"]["duplicate_records"] == 1
    assert payload["collection"]["malformed_lines"] == 2
    assert payload["complete"] is False
    assert payload["models"][0]["cost"] is None
    assert payload["totals"]["priced_tokens"] == 0
    table = run(DATA / "codex" / "repeated")
    assert "UNPRICED" in table.stdout
    assert "Ignored 2 unparseable line(s)" in table.stdout


def test_mid_session_counter_decrease_starts_a_new_segment():
    payload = report("reset")
    # Segment 1 ends at 1400 input + 260 output = 1660; segment 2 ends
    # at 300 input + 90 output = 390. Sum=2050, not max(1660,390).
    # Reads=300+70=370, writes=120+20=140, uncached=1700-370-140=1190.
    assert payload["models"][0]["tokens"] == {
        "input": 1190, "cache_read": 370, "cache_write_5m": 140,
        "cache_write_1h": 0, "output": 350, "total": 2050,
    }
    assert payload["collection"]["counter_resets"] == 1
    assert payload["totals"]["requests"] == 4
    assert "rate_limits" not in payload


def test_two_models_follow_the_latest_turn_context():
    payload = report("models")
    by_model = {m["model_id"]: m for m in payload["models"]}
    # A's first snapshot: 100+20=120. B's increment: (300-100)+(70-20)=250.
    assert by_model["gpt-5.2-codex"]["tokens"]["total"] == 120
    assert by_model["gpt-5.1-codex"]["tokens"]["total"] == 250
    assert by_model["gpt-5.1-codex"]["tokens"]["input"] == 140
    assert payload["totals"]["requests"] == 2
    assert payload["collection"]["duplicate_records"] == 1


def test_window_uses_the_prior_cumulative_baseline():
    payload = report("repeated", "--since", "2026-08-11", "--until", "2026-08-11")
    assert payload["totals"]["tokens"] == 600
    assert payload["totals"]["requests"] == 1
    assert payload["collection"]["filtered_out"] == 1
    assert payload["rate_limits"]["timestamp"] == "2026-08-11T00:02:00Z"
    prior = report("repeated", "--since", "2026-08-10", "--until", "2026-08-10")
    # The duplicate has a newer meter even though it adds no usage.
    assert prior["totals"]["tokens"] == 1200
    assert prior["rate_limits"]["primary"]["used_percent"] == 60
    assert prior["rate_limits"]["timestamp"] == "2026-08-10T23:59:00Z"


def test_meter_is_a_timestamped_server_value_and_uses_report_timezone():
    payload = report("repeated", "--tz", "America/Los_Angeles")
    meter = payload["rate_limits"]
    assert meter["source"] == "server_snapshot"
    assert meter["primary"]["used_percent"] == 62.5
    assert meter["primary"]["window_minutes"] == 10080
    assert meter["primary"]["resets_at_local"] == "2026-08-11T17:00:00-07:00"
    text = run(DATA / "codex" / "repeated", "--tz", "America/Los_Angeles").stdout
    assert "server snapshot at 2026-08-11T00:02:00Z" in text
    assert "Used: 62.5%" in text
    assert "10,080 minutes (weekly)" in text
    assert "not derived from the local token total" in text
    assert "rate limit" not in run(DATA / "codex" / "models").stdout
    empty = run(DATA / "codex" / "repeated", "--since", "2026-09-01", "--format", "json")
    assert empty.returncode == 0
    assert "rate_limits" not in json.loads(empty.stdout)


def _entries():
    path = DATA / "codex" / "models" / "rollout-models.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def _write(root, entries, name="rollout-test.jsonl"):
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text("\n".join(json.dumps(e) for e in entries) + "\n")


def test_meter_only_records_and_latest_across_files(tmp_path):
    def meter(stamp, used):
        return {"type": "event_msg", "timestamp": stamp, "payload": {
            "type": "token_count", "info": None,
            "rate_limits": {"primary": {"used_percent": used, "window_minutes": 10080,
                                        "resets_at": 1786492800}}}}
    _write(tmp_path, [meter("2026-08-11T00:04:00Z", 73)], "rollout-a.jsonl")
    _write(tmp_path, [meter("2026-08-11T00:01:00Z", 19)], "rollout-z.jsonl")
    proc = run(tmp_path, "--format", "json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["totals"]["tokens"] == 0
    assert payload["rate_limits"]["primary"]["used_percent"] == 73


@pytest.mark.parametrize("root_kind", ["missing", "empty", "wrong_name"])
def test_unavailable_source_exits_four_with_reason(tmp_path, root_kind):
    root = tmp_path / "sessions"
    if root_kind != "missing":
        root.mkdir()
    if root_kind == "wrong_name":
        (root / "other.jsonl").write_text("{}\n")
    proc = run(root)
    assert proc.returncode == 4
    assert not proc.stdout
    assert "unavailable for runtime 'codex'" in proc.stderr
    assert "--data-root" in proc.stderr


def test_codex_home_and_data_root_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    _write(tmp_path / "sessions", _entries())
    adapter = adapters.get_adapter("codex")
    assert adapter.availability(None).supported
    assert adapter.resolve_data_root(None) == tmp_path / "sessions"
    assert adapter.resolve_data_root(tmp_path / "override") == tmp_path / "override"


@pytest.mark.parametrize("value", [-1, 1.5, True, "100", None, []])
def test_malformed_counters_are_counted_not_coerced(tmp_path, value):
    entries = _entries()[:2]
    entries[1]["payload"]["info"]["total_token_usage"]["input_tokens"] = value
    _write(tmp_path, entries)
    proc = run(tmp_path, "--format", "json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["collection"]["invalid_records"] == 1
    assert payload["totals"]["tokens"] == 0


@pytest.mark.parametrize("field", ["cached_input_tokens", "cache_write_input_tokens", "reasoning_output_tokens"])
def test_impossible_subset_counts_are_rejected(tmp_path, field):
    entries = _entries()[:2]
    entries[1]["payload"]["info"]["total_token_usage"][field] = 1000
    _write(tmp_path, entries)
    payload = json.loads(run(tmp_path, "--format", "json").stdout)
    assert payload["collection"]["invalid_records"] == 1
    assert payload["totals"]["tokens"] == 0


def test_missing_turn_model_is_unpriced_not_dropped(tmp_path):
    _write(tmp_path, _entries()[1:2])
    payload = json.loads(run(tmp_path, "--format", "json").stdout)
    assert payload["unpriced_models"] == ["unknown-codex-model"]
    assert payload["totals"]["tokens"] == 120


@pytest.mark.parametrize("dataset,fmt,expected,exit_code", [
    ("priced", "table", "6b949e9da79bd26eae65f1e7f03c8cd40bc18035bd3a0eb7125dc744b47ebf6d", 0),
    ("priced", "json", "e75cc5a21e01521aaffc314d85b36b12aa72d6af8763fc5be82f8c9909a0b862", 0),
    ("unpriced", "table", "720ef0ef0bd44b44dcc67e56e04f650cf8d4b99ba43837f8162a8db936ab9169", 3),
    ("unpriced", "json", "bf9964565907f6d970ff83efaa22e50893038ea40c702e7353dd486372daa569", 3),
])
def test_claude_code_fixture_output_is_byte_identical(dataset, fmt, expected, exit_code):
    # SHA-256 of the existing fixture outputs, captured before adding Codex.
    # The explicit window keeps this compatibility check independent of today.
    #
    # The two `priced` hashes were re-pinned when server-side tool calls began
    # to be priced per call: that fixture records two web searches, which now
    # add a $0.02 row and $0.02 to the total. The `unpriced` hashes are
    # deliberately untouched -- that fixture records no server-tool calls, and
    # its output being unchanged is the actual compatibility claim: a date-only
    # window over records with no server-tool calls still renders byte for byte
    # as it did.
    #
    # Both JSON hashes were re-pinned once more when the Claude Code collection
    # block gained `files_skipped`; the only difference in either output is that
    # one added `"files_skipped": 0` line. Both table hashes are untouched.
    proc = run(DATA / dataset, "--runtime", "claude-code", "--since", "2026-08-01",
               "--until", "2026-08-31", "--format", fmt)
    assert proc.returncode == exit_code
    # Only the rate-table version stamp changes when unrelated model rates are added.
    rate_version = json.loads((SCRIPTS / "rates.json").read_text())["rate_table_version"]
    compatible = proc.stdout.replace(rate_version, "2026-09-02")
    assert hashlib.sha256(compatible.encode()).hexdigest() == expected


@pytest.mark.parametrize("field,value", [
    ("used_percent", float("nan")), ("used_percent", float("inf")),
    ("used_percent", True), ("used_percent", -1), ("window_minutes", 0),
    ("window_minutes", "10080"), ("resets_at", 10**100),
])
def test_invalid_meters_are_counted_without_hiding_valid_usage(tmp_path, field, value):
    entries = _entries()[:2]
    primary = {"used_percent": 52, "window_minutes": 10080, "resets_at": 1786492800}
    primary[field] = value
    entries[1]["payload"]["rate_limits"] = {"primary": primary}
    _write(tmp_path, entries)
    proc = run(tmp_path, "--format", "json")
    assert proc.returncode == 3
    payload = json.loads(proc.stdout)
    assert payload["totals"]["tokens"] == 120
    assert payload["collection"]["invalid_rate_limits"] == 1
    assert "rate_limits" not in payload


@pytest.mark.parametrize("timestamp", ["2026-08-11 not-an-instant", "not-a-date", None])
def test_unstampable_meters_report_timestamp_reason_without_losing_usage(tmp_path, timestamp):
    entries = _entries()[:2]
    entries[1]["timestamp"] = timestamp
    entries[1]["payload"]["rate_limits"] = {"primary": {
        "used_percent": 52, "window_minutes": 10080, "resets_at": 1786492800}}
    _write(tmp_path, entries)
    proc = run(tmp_path, "--format", "json")
    assert proc.returncode == 3
    payload = json.loads(proc.stdout)
    assert payload["totals"]["tokens"] == 120
    assert payload["collection"]["invalid_records"] == 0
    assert payload["collection"]["invalid_rate_limits"] == 0
    assert payload["collection"]["unstamped_rate_limits"] == 1
    assert "rate_limits" not in payload
    table = run(tmp_path)
    assert table.returncode == 3
    assert "Ignored 1 rate-limit snapshot(s) with missing or unparseable timestamps." in table.stdout
    assert "malformed rate-limit" not in table.stdout


@pytest.mark.parametrize("day,expected", [("2026-08-10", 0), ("2026-08-11", 1), ("2026-08-12", 0)])
@pytest.mark.parametrize("defect", ["limits", "primary", "timestamp"])
def test_meter_diagnostics_only_count_the_selected_window(tmp_path, day, expected, defect):
    limits = {"primary": {"used_percent": 52, "window_minutes": 10080,
                          "resets_at": 1786492800}}
    timestamp = day + "T12:00:00Z"
    if defect == "limits":
        limits = []
    elif defect == "primary":
        limits["primary"]["window_minutes"] = 0
    else:
        timestamp = day + " not-an-instant"
    entries = _entries()[:2]
    entries.append({"type": "event_msg", "timestamp": timestamp, "payload": {
        "type": "token_count", "info": None, "rate_limits": limits}})
    _write(tmp_path, entries)
    window = ("--since", "2026-08-11", "--until", "2026-08-11")
    proc = run(tmp_path, *window, "--format", "json")
    assert proc.returncode == 3
    payload = json.loads(proc.stdout)
    assert payload["totals"]["tokens"] == 120
    assert payload["collection"]["invalid_rate_limits"] == (expected if defect != "timestamp" else 0)
    assert payload["collection"]["unstamped_rate_limits"] == (expected if defect == "timestamp" else 0)
    assert "rate_limits" not in payload
    table = run(tmp_path, *window)
    assert table.returncode == 3
    assert ("rate-limit snapshot(s)" in table.stdout) == bool(expected)


@pytest.mark.parametrize("zone,expected", [("UTC", 1), ("America/Los_Angeles", 0)])
def test_meter_diagnostic_window_uses_local_day(tmp_path, zone, expected):
    _write(tmp_path, [{"type": "event_msg", "timestamp": "2026-08-11T00:30:00Z",
                       "payload": {"type": "token_count", "info": None, "rate_limits": []}}])
    proc = run(tmp_path, "--since", "2026-08-11", "--until", "2026-08-11",
               "--tz", zone, "--format", "json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["collection"]["invalid_rate_limits"] == expected
    assert payload["collection"]["unstamped_rate_limits"] == 0


@pytest.mark.parametrize("timestamp", ["not-a-date", "2026-08-99 bad timestamp", None])
@pytest.mark.parametrize("window", [
    ("--since", "2026-08-01"), ("--until", "2026-09-01"),
    ("--since", "2026-08-01", "--until", "2026-09-01"),
])
def test_meter_without_a_calendar_day_is_excluded_from_any_window(tmp_path, timestamp, window):
    _write(tmp_path, [{"type": "event_msg", "timestamp": timestamp, "payload": {
        "type": "token_count", "info": None, "rate_limits": {"primary": {
            "used_percent": 52, "window_minutes": 10080, "resets_at": 1786492800}}}}])
    proc = run(tmp_path, *window, "--format", "json")
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["collection"]["invalid_rate_limits"] == 0
    assert payload["collection"]["unstamped_rate_limits"] == 0
    assert "rate_limits" not in payload


def test_integer_meter_is_rendered_without_float_overflow(tmp_path):
    entries = _entries()[:2]
    entries[1]["payload"]["rate_limits"] = {"primary": {
        "used_percent": 10**400, "window_minutes": 10080, "resets_at": 1786492800}}
    _write(tmp_path, entries)
    proc = run(tmp_path)
    assert proc.returncode == 3, proc.stderr
    assert f"Used: {10**400}%" in proc.stdout


def test_inconsistent_total_and_subcounter_deltas_are_counted(tmp_path):
    entries = _entries()
    # Model B's otherwise-growing snapshot cannot reduce cumulative input.
    bad = entries[-1]
    usage = bad["payload"]["info"]["total_token_usage"]
    usage.update(input_tokens=90, output_tokens=300, total_tokens=390)
    _write(tmp_path, entries)
    payload = json.loads(run(tmp_path, "--format", "json").stdout)
    assert payload["collection"]["invalid_records"] == 1
    assert payload["totals"]["tokens"] == 120
    usage.update(input_tokens=300, output_tokens=70, total_tokens=999)
    _write(tmp_path, entries)
    payload = json.loads(run(tmp_path, "--format", "json").stdout)
    assert payload["collection"]["invalid_records"] == 1
    assert payload["totals"]["tokens"] == 120


def test_all_unreadable_rollouts_are_unavailable(tmp_path, monkeypatch):
    _write(tmp_path, _entries())
    original = Path.open
    def denied(path, *args, **kwargs):
        if path.parent == tmp_path and path.suffix == ".jsonl":
            raise PermissionError("unreadable fixture")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(adapters.RuntimeUnavailable, match="all 1 rollout file"):
        adapters.get_adapter("codex").collect(tmp_path, None, None, adapters.resolve_timezone("UTC"))


# Realistic event shapes, wholly synthetic names, timestamps and counters.
def _meter(used, reset=1786492800, stamp="2026-08-11T12:00:00Z", limit_id="codex", window=10080):
    return {"type": "event_msg", "timestamp": stamp, "payload": {
        "type": "token_count", "info": None, "rate_limits": {
            "limit_id": limit_id, "primary": {
                "used_percent": used, "window_minutes": window, "resets_at": reset}}}}


def _token(total_input, total_output=0, cached=0, written=0, stamp="2026-08-11T12:00:00Z"):
    return {"type": "event_msg", "timestamp": stamp, "payload": {
        "type": "token_count", "info": {"total_token_usage": {
            "input_tokens": total_input, "output_tokens": total_output,
            "cached_input_tokens": cached, "cache_write_input_tokens": written,
            "total_tokens": total_input + total_output}}}}


def _settings(tier):
    return {"type": "event_msg", "payload": {
        "type": "thread_settings_applied", "thread_settings": {"service_tier": tier}}}


def _context(cwd=None):
    payload = {"model": "gpt-6-astra"}
    if cwd is not None:
        payload["cwd"] = cwd
    return {"type": "turn_context", "payload": payload}


def _json(root, *args, exit_code=0):
    proc = run(root, "--format", "json", *args)
    assert proc.returncode == exit_code, proc.stderr
    return json.loads(proc.stdout)


def test_meter_newest_reset_cluster_highest_usage_is_order_independent(tmp_path):
    events = [_meter(99, 1786492800 - 604800, "2026-08-11T13:00:00Z"),
              _meter(70, 1786492800), _meter(50, 1786492806),
              _meter(60, 1786492810), _meter(100, 1786492799),
              _meter(0, limit_id="other-limit", window=300)]
    for index, event in enumerate(events):
        _write(tmp_path / "forward", [event], f"rollout-{index}.jsonl")
        _write(tmp_path / "reverse", [event], f"rollout-{len(events)-index}.jsonl")
    first = _json(tmp_path / "forward")["rate_limits"]
    assert first == _json(tmp_path / "reverse")["rate_limits"]
    assert first["primary"]["used_percent"] == 70
    assert first["primary"]["resets_at"] == 1786492800
    assert first["limit_id"] == "codex"


@pytest.mark.parametrize("limit_id,include", [("codex", True), (None, True), ("other-limit", False), ("", False), ([], False)])
def test_weekly_secondary_selection_is_bound_to_limit_id(tmp_path, limit_id, include):
    event = _meter(1, limit_id=limit_id, window=300)
    event["payload"]["rate_limits"]["secondary"] = _meter(42)["payload"]["rate_limits"]["primary"]
    _write(tmp_path, [event])
    payload = _json(tmp_path)
    assert ("rate_limits" in payload) is include
    if include:
        assert payload["rate_limits"]["primary"]["used_percent"] == 42
        assert payload["rate_limits"]["source_slot"] == "secondary"


@pytest.mark.parametrize("absent", [True, False])
def test_legacy_id_requires_weekly_and_ignores_newer_short_limit(tmp_path, absent):
    weekly = _meter(42, limit_id=None)
    short = _meter(0, limit_id=None, window=300, stamp="2026-08-11T13:00:00Z")
    if absent:
        del weekly["payload"]["rate_limits"]["limit_id"]
        del short["payload"]["rate_limits"]["limit_id"]
    _write(tmp_path, [weekly, short])
    assert _json(tmp_path)["rate_limits"]["primary"]["used_percent"] == 42


def test_mid_session_tier_changes_keep_each_speed_and_unknown_separate(tmp_path):
    _write(tmp_path, [_context(), _token(100), _settings("priority"),
                      _token(1100, 100, 100, 100), _settings("default"),
                      _token(1100, 100, 100, 100),  # duplicate, no Standard request
                      _context(), _token(2100, 200, 200, 200),
                      _settings("ultrafast"), _token(3100, 300, 300, 300),
                      _settings(None), _token(3200, 300, 300, 300)])
    payload = _json(tmp_path, exit_code=3)
    rows = {r["service_tier"]: r for r in payload["models"]}
    assert set(rows) == {"fast", "standard", "ultrafast", "unknown"}
    assert {r["model_id"] for r in rows.values()} == {"gpt-6-astra"}
    assert rows["unknown"]["tokens"]["total"] == 200
    assert rows["unknown"]["requests"] == 2
    assert rows["unknown"]["cost"] is None
    # 800 uncached*10 + 100 read*1 + 100 write*12.5 + 100 output*50 = 14350/M.
    assert rows["standard"]["cost"] == "0.014350"
    assert rows["fast"]["cost"] == "0.028700"
    assert rows["ultrafast"]["cost"] == "0.086100"
    assert rows["fast"]["tokens"]["total"] == rows["standard"]["tokens"]["total"] == 1100
    assert rows["standard"]["requests"] == rows["fast"]["requests"] == 1
    table = run(tmp_path).stdout
    assert "(USD, published rates)" in table
    assert all(label in table for label in ("Tier", "Fast", "Standard", "Ultrafast", "Unknown"))


@pytest.mark.parametrize("tier", ["priority", "fast"])
def test_tier_settings_and_baseline_before_window_are_preserved(tmp_path, tier):
    _write(tmp_path, [_context(), _settings(tier), _token(100, stamp="2026-08-10T12:00:00Z"),
                      _context(), _token(200)])
    payload = _json(tmp_path, "--since", "2026-08-11")
    assert payload["totals"]["tokens"] == 100
    assert payload["models"][0]["service_tier"] == "fast"
    assert payload["totals"]["cost"] == "0.002000"


@pytest.mark.parametrize("prompt,expected", [(272000, "2.720100"), (272001, "5.440170")])
def test_astra_long_context_boundary_and_fast_multiplier(tmp_path, prompt, expected):
    _write(tmp_path, [_context(), _settings("default"), _token(prompt, 2)])
    assert _json(tmp_path)["totals"]["cost"] == expected
    _write(tmp_path, [_context(), _settings("priority"), _token(prompt, 2)])
    from decimal import Decimal
    assert Decimal(_json(tmp_path)["totals"]["cost"]) == Decimal(expected) * 2


def test_cwd_filter_exact_matching_keeps_account_meter(tmp_path):
    project = str(tmp_path / "project")
    for index, cwd in enumerate((project, project + "-other", project + "/.worktrees/task", None)):
        _write(tmp_path, [_context(cwd), _settings("default"), _token((index + 1) * 100),
                          _meter((index + 1) * 10)], f"rollout-{index}.jsonl")
    unfiltered = _json(tmp_path)
    filtered = _json(tmp_path, "--cwd", project + "/.")
    assert unfiltered["totals"]["tokens"] == 1000
    assert filtered["totals"]["tokens"] == 100
    assert filtered["rate_limits"] == unfiltered["rate_limits"]
    assert filtered["rate_limits"]["primary"]["used_percent"] == 40
    assert filtered["project_filter"] == {"cwd": project, "match": "exact", "meter_scope": "account"}
    assert filtered["collection"]["cwd_filtered_out"] == 3
    assert "meter remains account-wide" in run(tmp_path, "--cwd", project).stdout
    assert _json(tmp_path, "--cwd", project + "/missing")["totals"]["tokens"] == 0


def test_session_cwd_is_not_reassigned_by_later_turn_context(tmp_path):
    project = str(tmp_path / "project")
    _write(tmp_path, [{"type": "session_meta", "payload": {"cwd": project}},
                      _context(project + "/child"), _settings("default"), _token(100)])
    assert _json(tmp_path, "--cwd", project)["totals"]["tokens"] == 100
    proc = run(tmp_path, "--runtime", "claude-code", "--cwd", project)
    assert proc.returncode == 2
    assert "only with --runtime codex" in proc.stderr


@pytest.mark.parametrize("rule", [[], {"input_tokens_above": True},
    {"input_tokens_above": 272000, "input_multiplier": "NaN", "output_multiplier": "1.5"},
    {"input_tokens_above": 272000, "input_multiplier": "2"}])
def test_malformed_long_context_rule_has_controlled_error(tmp_path, rule):
    rates = json.loads((SCRIPTS / "rates.json").read_text())
    rates["models"]["gpt-6-astra"]["long_context"] = rule
    rates_path = tmp_path / "rates.json"
    rates_path.write_text(json.dumps(rates))
    _write(tmp_path, [_context(), _settings("default"), _token(100)])
    proc = run(tmp_path, "--rates", str(rates_path))
    assert proc.returncode == 2
    assert "long_context" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_optional_null_long_context_rule_is_absent(tmp_path):
    rates = json.loads((SCRIPTS / "rates.json").read_text())
    rates["models"]["gpt-6-astra"]["long_context"] = None
    rates_path = tmp_path / "rates.json"
    rates_path.write_text(json.dumps(rates))
    _write(tmp_path, [_context(), _settings("default"), _token(100)])
    assert _json(tmp_path, "--rates", str(rates_path))["totals"]["cost"] == "0.001000"


@pytest.mark.parametrize("window,include", [(10078, False), (10079, True),
    (10080, True), (10081, True), (10082, False), (20160, False)])
@pytest.mark.parametrize("slot", ["primary", "secondary"])
def test_weekly_duration_tolerance_is_bounded(tmp_path, window, include, slot):
    event = _meter(42, window=window)
    limits = event["payload"]["rate_limits"]
    limits[slot] = limits.pop("primary")
    _write(tmp_path, [event])
    payload = _json(tmp_path)
    assert ("rate_limits" in payload) is include
    if include:
        assert payload["rate_limits"]["primary"]["window_minutes"] == window
        assert payload["rate_limits"]["source_slot"] == slot
        assert f"{window:,} minutes (weekly)" in run(tmp_path).stdout


def test_cwd_exclusions_count_only_in_window_increments(tmp_path):
    project = str(tmp_path / "project")
    for index, cwd in enumerate((project, project + "-other")):
        _write(tmp_path, [_context(cwd), _settings("default"),
            _token(100, stamp="2026-08-10T12:00:00Z"),
            _token(150), _token(150),  # duplicate is not an exclusion
            _meter(20 + index),
            _token(200, stamp="2026-08-12T12:00:00Z")], f"rollout-{index}.jsonl")
    args = ("--since", "2026-08-11", "--until", "2026-08-11")
    unfiltered = _json(tmp_path, *args)
    filtered = _json(tmp_path, *args, "--cwd", project)
    assert unfiltered["totals"]["tokens"] == 100
    assert filtered["totals"]["tokens"] == 50
    assert filtered["rate_limits"] == unfiltered["rate_limits"]
    assert filtered["collection"]["cwd_filtered_out"] == 1
    assert filtered["collection"]["filtered_out"] == 4
    assert "1 in-window increment(s) excluded by the cwd filter." in run(
        tmp_path, *args, "--cwd", project).stdout


# Realistic rollout shapes; all counters, filenames and event identities are synthetic.
# Costs are independently derived from published per-million prices, not rates.json.
_CODEX_RATES = [
    ("gpt-6-astra", "0.143500", "10", "1", "12.50", "50", True),
    ("gpt-6.3-astra", "0.114400", "8", "0.40", "10", "40", True),
    ("gpt-6.2-astra", "0.114400", "8", "0.40", "10", "40", True),
    ("gpt-6.2-sol", "0.028600", "2", "0.10", "2.50", "10", True),
    ("gpt-6.1-terra", "0.014300", "1", "0.05", "1.25", "5", True),
    ("gpt-6.1-sol", "0.028600", "2", "0.10", "2.50", "10", True),
    ("gpt-5.6-sol", "0.076750", "5", "0.50", "6.25", "30", True),
    ("gpt-5.6", "0.076750", "5", "0.50", "6.25", "30", True),
    ("gpt-5.6-terra", "0.030700", "2", "0.20", "2.50", "12", True),
    ("gpt-5.6-luna", "0.003070", "0.20", "0.02", "0.25", "1.20", True),
    ("gpt-5.5", "0.075500", "5", "0.50", "5", "30", True),
    ("gpt-5.4", "0.037750", "2.50", "0.25", "2.50", "15", True),
    ("gpt-5.4-mini", "0.011325", "0.75", "0.075", "0.75", "4.50", False),
    ("gpt-5.2", "0.029925", "1.75", "0.175", "1.75", "14", False),
    ("gpt-5.3-codex", "0.029925", "1.75", "0.175", "1.75", "14", False),
]
_ULTRAFAST_MULTIPLIERS = {"gpt-6-astra": 6, "gpt-6.1-sol": 6, "gpt-6.2-astra": 3, "gpt-6.2-sol": 3}
_FAST_MULTIPLIERS = {"gpt-5.5": Decimal("2.5")}
_SHORT_CONTEXT_FAST = {"gpt-5.4", "gpt-5.5"}


@pytest.mark.parametrize("model,expected,inp,read,write,out,long", _CODEX_RATES)
def test_added_codex_models_price_disjoint_cache_classes(tmp_path, model, expected, inp, read, write, out, long):
    context = {"type": "turn_context", "payload": {"model": model}}
    # 8000 uncached + 1000 read + 1000 write + 1000 output = 11000 tokens.
    for setting, tier, multiplier in (
        ("default", "standard", 1),
        ("priority", "fast", _FAST_MULTIPLIERS.get(model, 2)),
        ("ultrafast", "ultrafast", _ULTRAFAST_MULTIPLIERS.get(model)),
        (None, "unknown", None),
    ):
        _write(tmp_path, [context, _settings(setting), _token(10000, 1000, 1000, 1000)])
        result = _json(tmp_path, exit_code=0 if multiplier is not None else 3)
        assert result["totals"]["tokens"] == 11000
        assert result["models"][0]["service_tier"] == tier
        if multiplier is not None:
            assert Decimal(result["totals"]["cost"]) == Decimal(expected) * multiplier
            assert result["totals"]["priced_tokens"] == 11000
            assert result["unpriced_models"] == []
        else:
            assert result["models"][0]["cost"] is None
            assert result["totals"]["priced_tokens"] == 0
            assert result["unpriced_models"] == [model]


@pytest.mark.parametrize("model,expected,inp,read,write,out,long", _CODEX_RATES)
@pytest.mark.parametrize("prompt", [272000, 272001])
def test_added_codex_context_boundary_prices_full_increment(tmp_path, model, expected, inp, read, write, out, long, prompt):
    context = {"type": "turn_context", "payload": {"model": model}}
    # Input consists of prompt-200000 uncached, 100000 reads and 100000 writes.
    input_cost = Decimal(prompt - 200000) * Decimal(inp) + 100000 * (Decimal(read) + Decimal(write))
    output_cost = 2000 * Decimal(out)
    if long and prompt > 272000:
        input_cost *= 2
        output_cost *= Decimal("1.5")
    speeds = {"default": 1, "priority": _FAST_MULTIPLIERS.get(model, 2)}
    if model in _ULTRAFAST_MULTIPLIERS:
        speeds["ultrafast"] = _ULTRAFAST_MULTIPLIERS[model]
    for setting, multiplier in speeds.items():
        _write(tmp_path, [context, _settings(setting), _token(prompt, 2000, 100000, 100000)])
        if setting == "priority" and model in _SHORT_CONTEXT_FAST and prompt > 272000:
            assert _json(tmp_path, exit_code=3)["models"][0]["cost"] is None
        else:
            cost = (input_cost + output_cost) / 1000000 * multiplier
            assert _json(tmp_path)["totals"]["cost"] == f"{cost:.6f}"


@pytest.mark.parametrize("first_prompt", [272000, 272001])
def test_context_limited_fast_row_reports_priced_subtotal_in_both_orders(tmp_path, first_prompt):
    context = {"type": "turn_context", "payload": {"model": "gpt-5.4"}}
    _write(tmp_path, [context, _settings("priority"), _token(first_prompt, 2000, 100000, 100000),
                      _token(544001, 4000, 200000, 200000)])
    report = _json(tmp_path, exit_code=3)
    assert not report["complete"]
    assert report["unpriced_models"] == ["gpt-5.4"]
    row, = report["models"]
    assert row["service_tier"] == "fast"
    assert row["requests"] == 2 and row["tokens"]["total"] == 548001
    assert not row["priced"] and row["cost"] is None
    # 72K uncached at 5 + 100K read at 0.50 + 100K write at 5 + 2K output at 30.
    assert row["priced_cost"] == report["totals"]["cost"] == "0.970000"
    assert row["priced_requests"] == report["totals"]["priced_requests"] == 1
    assert row["priced_tokens"] == report["totals"]["priced_tokens"] == 274000
    output = run(tmp_path)
    assert output.returncode == 3
    assert "0.97 partial" in output.stdout
    assert "Cost covers 274,000 of the 548,001 token(s) shown." in output.stdout


@pytest.mark.parametrize("limit", [True, 0, -1, 272000.0, "272000"])
def test_non_integer_or_nonpositive_speed_context_limit_is_rejected(tmp_path, limit):
    rates = json.loads((SCRIPTS / "rates.json").read_text())
    rates["models"]["gpt-5.4"]["speeds"]["fast"]["max_input_tokens"] = limit
    rates_file = tmp_path / "rates.json"
    rates_file.write_text(json.dumps(rates))
    result = run(tmp_path, "--rates", str(rates_file))
    assert result.returncode == 2
    assert "models.gpt-5.4.speeds.fast.max_input_tokens must be a positive integer" in result.stderr


@pytest.mark.parametrize("model", ["codex-auto-review", "gpt-6.1-astra", "gpt-6.1-sol-near-miss", "gpt-6.1-terra-near-miss"])
def test_unpublished_model_prices_are_not_guessed_or_non_billable(tmp_path, model):
    _write(tmp_path, [{"type": "turn_context", "payload": {"model": model}},
                      _settings("default"), _token(1000, 100)])
    result = _json(tmp_path, exit_code=3)
    assert result["unpriced_models"] == [model]
    assert result["models"][0]["cost"] is None
    assert result["totals"]["tokens"] == 1100
    assert result["totals"]["priced_tokens"] == 0
    assert not result["non_billable_models"]


# The auto-review (guardian) thread shape: its session_meta names the thread
# source, and in a ChatGPT-signed-in session every token_count carries the plan
# in rate_limits. Synthetic values; the field names are the inspected ones.
_GUARDIAN_META = {
    "thread_source": {"thread_source": "guardian_review", "source": {"subagent": {"other": "guardian"}}},
    "subagent_only": {"source": {"subagent": {"other": "guardian"}}},
}


def _review_rollout(meta="thread_source", plan="pro", stamp="2026-10-20T12:00:00Z"):
    entries = []
    if meta is not None:
        entries.append({"type": "session_meta", "payload": _GUARDIAN_META[meta]})
    entries += [{"type": "turn_context", "payload": {"model": "codex-auto-review"}},
                _settings("default")]
    token = _token(1000, 100, stamp=stamp)
    limits = _meter(10, stamp=stamp)["payload"]["rate_limits"]
    if plan is not None:
        limits["plan_type"] = plan
    token["payload"]["rate_limits"] = limits
    return entries + [token]


@pytest.mark.parametrize("meta", sorted(_GUARDIAN_META))
def test_auto_review_under_a_chatgpt_plan_is_shown_but_off_the_plan_total(tmp_path, meta):
    _write(tmp_path, _review_rollout(meta), "rollout-review.jsonl")
    work = _token(1000, 100, stamp="2026-10-20T13:00:00Z")
    work["payload"]["rate_limits"] = {"limit_id": "codex", "plan_type": "pro"}
    _write(tmp_path, [_context(), _settings("default"), work], "rollout-work.jsonl")

    payload = _json(tmp_path)  # exit 0: a plan-exempt row is not an unpriced one
    rows = {row["model_id"]: row for row in payload["models"]}
    review = rows["codex-auto-review"]
    assert (review["billable"], review["plan_exempt"], review["cost"]) == (False, True, None)
    assert review["tokens"]["total"] == 1100
    assert rows["gpt-6-astra"]["plan_exempt"] is False
    assert payload["unpriced_models"] == payload["non_billable_models"] == []
    assert payload["complete"] is True
    # The token total still shows everything; the plan-exempt share is split out.
    assert payload["totals"]["tokens"] == 2200
    assert payload["totals"]["plan_exempt_tokens"] == 1100
    assert payload["totals"]["plan_exempt_requests"] == 1
    assert payload["totals"]["priced_tokens"] == 1100
    # 1000 uncached x 10 + 100 output x 50 = 15000 per million.
    assert payload["totals"]["cost"] == "0.015000"

    table = run(tmp_path).stdout
    assert "plan-exempt" in table
    assert "Plan-exempt: 1,100 token(s) in 1 request(s)" in table


@pytest.mark.parametrize("case,rollout", [
    ("no plan in rate_limits: API-key sign-in", _review_rollout(plan=None)),
    ("before auto-review became free", _review_rollout(stamp="2026-10-05T23:59:59Z")),
    ("model alone, not the guardian thread", _review_rollout(meta=None)),
])
def test_auto_review_without_plan_evidence_keeps_todays_treatment(tmp_path, case, rollout):
    _write(tmp_path, rollout)
    payload = _json(tmp_path, exit_code=3)
    row = payload["models"][0]
    assert (row["billable"], row["plan_exempt"], row["cost"]) == (True, False, None), case
    assert payload["unpriced_models"] == ["codex-auto-review"]
    assert payload["totals"]["plan_exempt_tokens"] == 0
    assert "Plan-exempt:" not in run(tmp_path).stdout


def test_a_rollout_reached_through_a_link_is_counted_once(tmp_path):
    day = tmp_path / "sessions" / "2026" / "08" / "11"
    _write(day, [_context(), _token(100)], "rollout-a.jsonl")
    (day / "rollout-link.jsonl").symlink_to(day / "rollout-a.jsonl")
    os.link(day / "rollout-a.jsonl", day / "rollout-hard.jsonl")
    (tmp_path / "sessions" / "latest").symlink_to(day, target_is_directory=True)
    # A linked folder that is not a date can lead anywhere, so it stays closed.
    _write(tmp_path / "repo", [_context(), _token(7000)], "rollout-sample.jsonl")
    for name in ("skills", "12345678", "references/2026", "references/12345678", "08"):
        link = tmp_path / "sessions" / name
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(tmp_path / "repo", target_is_directory=True)
    # A day that was moved away and linked back is read.
    _write(tmp_path / "moved", [_context(), _token(20)], "rollout-b.jsonl")
    (day.parent / "12").symlink_to(tmp_path / "moved", target_is_directory=True)
    payload = _json(tmp_path / "sessions", exit_code=3)
    assert payload["totals"]["tokens"] == 120
    assert payload["collection"]["files_scanned"] == 2


# --- Compressed rollouts -----------------------------------------------------

HAS_DECODER = getattr(adapters, "_zstd", None) is not None or shutil.which("zstd") is not None
needs_decoder = pytest.mark.skipif(not HAS_DECODER, reason="no zstd decoder on this machine")


def _zstd_frame(data: bytes) -> bytes:
    """A valid zstd frame whose blocks are stored, so no compressor is needed."""
    # Magic, a header asking for a 1 MiB window, then blocks of at most 128 KiB:
    # each a 3-byte header (size << 3 | type << 1 | last; type 0 is "stored").
    out = b"\x28\xb5\x2f\xfd\x00\x50"
    blocks = [data[i:i + 131072] for i in range(0, len(data), 131072)] or [b""]
    for index, block in enumerate(blocks):
        last = index == len(blocks) - 1
        out += (len(block) << 3 | last).to_bytes(3, "little") + block
    return out


def _write_zst(root, entries, name="rollout-old.jsonl.zst", last_written=None, cut=0):
    root.mkdir(parents=True, exist_ok=True)
    data = _zstd_frame(("\n".join(json.dumps(e) for e in entries) + "\n").encode())
    path = root / name
    path.write_bytes(data[:len(data) - cut])
    if last_written is not None:
        stamp = adapters._parse_instant(last_written).timestamp()
        os.utime(path, (stamp, stamp))
    return path


def _priced(tokens, stamp="2026-08-11T12:00:00Z"):
    return [_context(), _settings("default"), _token(tokens, stamp=stamp)]


def _collect(root, since=None):
    bound = adapters.Bound(text=since, day=since) if since else None
    return adapters.get_adapter("codex").collect(
        root, bound, None, adapters.resolve_timezone("UTC"))


@pytest.fixture
def no_decoder(monkeypatch):
    monkeypatch.setattr(adapters, "_zstd", None)
    monkeypatch.setattr(adapters.shutil, "which", lambda name: None)


def _main(capsys, root, *args):
    code = usage_cost.main(["--runtime", "codex", "--data-root", str(root), "--tz", "UTC", *args])
    return code, capsys.readouterr()


@needs_decoder
def test_compressed_rollouts_are_read_like_plain_ones(tmp_path):
    filler = {"type": "response_item", "payload": {"text": "x" * 300_000}}
    _write(tmp_path, _priced(100), "rollout-new.jsonl")
    path = _write_zst(tmp_path / "2026", [filler, *_priced(20)])
    # The same file under a second name, and copies of a rollout read already.
    _write_zst(tmp_path / "archived_sessions", _priced(100), "rollout-new.jsonl.zst")
    (tmp_path / "2026" / "rollout-link.jsonl.zst").symlink_to(path)
    _write_zst(tmp_path, _priced(100), "rollout-new.jsonl.zst")
    payload = _json(tmp_path)
    assert payload["totals"]["tokens"] == 120
    assert payload["complete"] is True
    assert payload["collection"]["files_scanned"] == 2
    assert payload["collection"]["compressed_unread"] == 0
    assert "INCOMPLETE" not in run(tmp_path).stdout


@needs_decoder
def test_a_store_of_only_compressed_rollouts_is_available(tmp_path):
    _write_zst(tmp_path, _priced(20))
    assert _json(tmp_path)["totals"]["tokens"] == 20


@needs_decoder
def test_a_damaged_compressed_rollout_makes_the_report_incomplete(tmp_path):
    _write(tmp_path, _priced(100), "rollout-new.jsonl")
    _write_zst(tmp_path, _priced(20), cut=10)
    payload = _json(tmp_path, exit_code=3)
    assert payload["complete"] is False
    assert payload["collection"]["compressed_unread"] == 1
    assert "could not be read in full" in run(tmp_path).stdout
    assert "Python 3.14" not in run(tmp_path).stdout  # a decoder is there


@pytest.mark.skipif(shutil.which("zstd") is None, reason="no zstd command on this machine")
def test_the_zstd_command_is_used_without_a_library(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters, "_zstd", None)
    path = _write_zst(tmp_path / "store", _priced(20))
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / "rollout-a.jsonl.zst").symlink_to(path)
    result = _collect(tmp_path / "linked")
    assert [r.input_tokens for r in result.records] == [20]
    assert result.compressed_unread == 0


def test_unread_compressed_rollouts_are_counted_and_make_it_incomplete(
    tmp_path, no_decoder, capsys
):
    """One window read USD 8.14 of USD 498.87 and exited 0 without a word."""
    _write(tmp_path, _priced(100), "rollout-new.jsonl")
    _write_zst(tmp_path, _priced(20), last_written="2026-08-11T12:00:00Z")
    window = ("--since", "2026-08-01")
    code, output = _main(capsys, tmp_path, *window)
    assert code == 3
    assert "INCOMPLETE: 1 compressed rollout file(s) (.jsonl.zst)" in output.out
    assert "Python 3.14 or later, or the zstd command" in output.out
    code, output = _main(capsys, tmp_path, *window, "--format", "json")
    payload = json.loads(output.out)
    assert code == 3
    assert payload["complete"] is False
    assert payload["totals"]["tokens"] == 100
    assert payload["collection"]["compressed_unread"] == 1


def test_a_compressed_rollout_older_than_the_window_leaves_no_gap(tmp_path, no_decoder, capsys):
    """It can hold nothing in the window, so it must not raise a false alarm."""
    _write(tmp_path, _priced(100, stamp="2026-08-20T12:00:00Z"), "rollout-new.jsonl")
    _write_zst(tmp_path, _priced(20), last_written="2026-08-11T12:00:00Z")
    code, output = _main(capsys, tmp_path, "--since", "2026-08-20", "--format", "json")
    payload = json.loads(output.out)
    assert code == 0
    assert payload["totals"]["tokens"] == 100
    assert payload["collection"]["compressed_unread"] == 0
    assert payload["collection"]["files_skipped"] == 1


def test_only_the_periods_an_unread_rollout_reaches_are_marked_partial(
    tmp_path, no_decoder, capsys, monkeypatch
):
    monkeypatch.setattr(usage_cost, "current_day", lambda zone: date(2026, 8, 20))  # a Thursday
    _write(tmp_path, _priced(100, stamp="2026-08-20T12:00:00Z"), "rollout-new.jsonl")
    _write_zst(tmp_path, _priced(20), last_written="2026-08-18T23:59:00Z")
    code, output = _main(capsys, tmp_path, "--format", "json")
    complete = {row["key"]: row["complete"] for row in json.loads(output.out)["summary"]}
    assert code == 3
    assert complete == {"today": True, "yesterday": True, "this_week": False}
    _, output = _main(capsys, tmp_path)
    assert "or compressed rollouts that could not be read" in output.out


def test_only_unread_compressed_rollouts_is_unavailable_not_zero(tmp_path, no_decoder, capsys):
    _write_zst(tmp_path, _priced(20))
    code, output = _main(capsys, tmp_path)
    assert code == 4
    assert not output.out
    assert "zstd command" in output.err


@pytest.mark.parametrize("linked,root", [
    ("sessions/2026", "sessions"), ("sessions/2026/08", "sessions"),
    ("sessions/2026/08/11", "sessions"), ("sessions/2026/08/11", "."),
    ("sessions/2026/08/11", "sessions/2026"), ("sessions/2026/08/11", "sessions/2026/08"),
])
def test_a_linked_date_folder_is_read_at_every_level(tmp_path, linked, root):
    link = tmp_path / linked
    deeper = Path("2026/08/11").parts[len(Path(linked).parts) - 1:]
    _write(tmp_path.joinpath("elsewhere", *deeper), _priced(20))
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    if root == ".":
        shutil.move(tmp_path / "elsewhere", tmp_path.parent / f"{tmp_path.name}-elsewhere")
        link.unlink()
        link.symlink_to(tmp_path.parent / f"{tmp_path.name}-elsewhere", target_is_directory=True)
    assert _json(tmp_path / root)["totals"]["tokens"] == 20


@needs_decoder
@pytest.mark.parametrize("alias", ["rollout-a", "rollout-z"])
@pytest.mark.parametrize("target,suffix", [("plain", ""), ("compressed", ".zst")])
@pytest.mark.parametrize("hard", [True, False])
def test_a_second_name_never_doubles_a_session(tmp_path, alias, target, suffix, hard):
    """The names were compared one at a time, so the sort order decided the total."""
    _write(tmp_path, _priced(120), "rollout-m.jsonl")
    _write_zst(tmp_path, _priced(120), "rollout-m.jsonl.zst")
    real, link = tmp_path / f"rollout-m.jsonl{suffix}", tmp_path / f"{alias}.jsonl{suffix}"
    os.link(real, link) if hard else link.symlink_to(real)
    payload = _json(tmp_path)
    assert payload["totals"]["tokens"] == 120
    assert payload["collection"]["files_scanned"] == 1


@needs_decoder
@pytest.mark.parametrize("damaged", [None, "a", "b", "both"])
def test_copies_of_a_compressed_session_count_once(tmp_path, damaged):
    for folder in ("a", "b"):
        _write_zst(tmp_path / folder, _priced(120), cut=10 if damaged in (folder, "both") else 0)
    if damaged == "both":
        _write(tmp_path, _priced(7), "rollout-new.jsonl")
    payload = _json(tmp_path, exit_code=3 if damaged == "both" else 0)
    assert payload["collection"]["compressed_unread"] == (damaged == "both")
    if damaged != "both":
        assert payload["totals"]["tokens"] == 120


@needs_decoder
def test_an_empty_rollout_does_not_hide_its_compressed_copy(tmp_path):
    (tmp_path / "rollout-old.jsonl").write_text("")
    _write_zst(tmp_path, _priced(20))
    assert _json(tmp_path)["totals"]["tokens"] == 20


@pytest.mark.parametrize("runtime", ["codex", "claude-code"])
def test_a_window_from_the_first_day_reads_everything(tmp_path, runtime):
    _write(tmp_path, _priced(20))
    proc = run(tmp_path, "--runtime", runtime, "--since", "0001-01-01", "--format", "json")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["totals"]["tokens"] == (20 if runtime == "codex" else 0)
