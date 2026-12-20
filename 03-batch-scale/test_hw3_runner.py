"""Tests unitarios (TDD) para el controlador modular `hw3_runner.py` ($0 GPU)."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from hw3_runner import (
    DEFAULT_BUDGET_USD,
    DEFAULT_SPOT_RATE_USD_H,
    EST_JOB_MINUTES,
    _is_transient_judge_error,
    build_gemma_user_messages,
    build_job_create_args,
    check_budget_admission,
    compute_hw3_summary,
    compute_wall_minutes,
    resolve_job_end_time,
    should_stop_before_next_wave,
    should_stop_for_deadline,
    verify_fingerprints_unchanged,
)

EXPECTED_SUMMARY_KEYS = {
    "records",
    "completed_records",
    "outcome",
    "job_ids",
    "peak_parallel_jobs",
    "actual_wall_min",
    "total_cost_usd",
    "accepted_illustrations",
    "reviewed_illustrations",
    "completed_before_interruption",
    "generated_on_resume",
    "regenerated_count",
}


def test_default_budget_admits_planned_9_jobs_and_200_reviews():
    est = check_budget_admission(
        estimated_gpu_hours=9 * EST_JOB_MINUTES / 60,
        spot_rate=DEFAULT_SPOT_RATE_USD_H,
        num_orders=200,
        budget_usd=DEFAULT_BUDGET_USD,
    )
    assert est <= DEFAULT_BUDGET_USD


def test_check_budget_admission_blocks_over_budget():
    with pytest.raises(ValueError, match="presupuesto"):
        check_budget_admission(
            estimated_gpu_hours=2.0,
            spot_rate=2.07,
            num_orders=200,
            budget_usd=2.50,
        )


def test_resolve_job_end_time_handles_finished_cancelled_failed_and_observed():
    observed = datetime(2026, 12, 21, 10, 15, 0, tzinfo=UTC)

    # Caso 1: finished_at presente en status
    info_done = {
        "status": {"state": "COMPLETED", "finished_at": "2026-12-21T10:07:30+00:00"}
    }
    assert resolve_job_end_time(info_done, [], observed) == datetime(
        2026, 12, 21, 10, 7, 30, tzinfo=UTC
    )

    # Caso 2: CANCELLED sin finished_at -> usa operación "cancel job"
    info_cancelled = {"status": {"state": "CANCELLED"}}
    ops_cancel = [
        {"description": "create job", "finished_at": "2026-12-21T10:01:00+00:00"},
        {"description": "Cancel Job", "finished_at": "2026-12-21T10:06:12+00:00"},
    ]
    assert resolve_job_end_time(info_cancelled, ops_cancel, observed) == datetime(
        2026, 12, 21, 10, 6, 12, tzinfo=UTC
    )

    # Caso 3: FAILED durante arranque sin finished_at -> usa operación "create job"
    info_failed = {"status": {"state": "FAILED"}}
    ops_failed = [
        {
            "description": "create job",
            "finished_at": "2026-12-21T10:02:45+00:00",
            "status": {"message": "startup was interrupted by preemption"},
        }
    ]
    assert resolve_job_end_time(info_failed, ops_failed, observed) == datetime(
        2026, 12, 21, 10, 2, 45, tzinfo=UTC
    )

    # Caso 4: sin finished_at ni operación relevante -> usa observed_end
    assert resolve_job_end_time(info_cancelled, [], observed) == observed


def test_compute_wall_minutes_includes_optional_run_end_after_last_job():
    timings = {
        "group-01": {
            "created": "2026-12-21T09:00:00+00:00",
            "finished": "2026-12-21T09:07:00+00:00",
            "observed": "2026-12-21T09:07:10+00:00",
        },
        "group-02": {
            "created": "2026-12-21T09:30:00+00:00",
            "finished": "2026-12-21T09:45:00+00:00",
            "observed": "2026-12-21T09:45:05+00:00",
        },
    }
    fallback = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
    assert compute_wall_minutes(timings, fallback) == pytest.approx(45.0)
    judge_end = datetime(2026, 12, 21, 9, 48, 0, tzinfo=UTC)
    assert compute_wall_minutes(timings, fallback, run_end=judge_end) == pytest.approx(48.0)
    assert compute_wall_minutes({}, fallback) == 0.0


def test_should_stop_before_next_wave_enforces_budget_limit():
    assert (
        should_stop_before_next_wave(
            spent_gpu_usd=1.0,
            next_wave_jobs=1,
            spot_rate=2.07,
            num_orders=200,
            budget_usd=2.50,
            est_job_minutes=7.5,
        )
        is False
    )
    assert (
        should_stop_before_next_wave(
            spent_gpu_usd=2.10,
            next_wave_jobs=1,
            spot_rate=2.07,
            num_orders=200,
            budget_usd=2.50,
            est_job_minutes=7.5,
        )
        is True
    )


def test_should_stop_for_deadline():
    start = datetime(2026, 12, 21, 9, 0, 0, tzinfo=UTC)
    assert should_stop_for_deadline(start, start + timedelta(minutes=119), 120.0) is False
    assert should_stop_for_deadline(start, start + timedelta(minutes=120), 120.0) is True
    assert should_stop_for_deadline(None, start, 120.0) is False


def test_is_transient_judge_error_covers_http_and_transport_codes():
    for msg in ("HTTP 500", "502 Bad Gateway", "504 Gateway Timeout", "429 rate limit", "529 overloaded", "Service unavailable"):
        assert _is_transient_judge_error(RuntimeError(msg)) is True
    assert _is_transient_judge_error(ValueError("invalid json schema")) is False


def test_compute_hw3_summary_exact_schema_and_zero_redraw():
    summary = compute_hw3_summary(
        records=200,
        completed_records=200,
        outcome="completed",
        job_ids=["job-1", "job-1-resume", "job-2"],
        peak_parallel_jobs=1,
        actual_wall_min=62.5,
        gpu_cost_usd=1.2345,
        judge_cost_usd=0.0455,
        accepted_illustrations=142,
        reviewed_illustrations=200,
        completed_before_interruption=["k01", "k02", "k03", "k04", "k05"],
        generated_on_resume=["k06", "k07", "k08"],
    )

    assert set(summary.keys()) == EXPECTED_SUMMARY_KEYS
    assert summary["records"] == 200
    assert summary["completed_records"] == 200
    assert summary["regenerated_count"] == 0
    assert summary["total_cost_usd"] == 1.28
    assert summary["accepted_illustrations"] == 142
    assert summary["reviewed_illustrations"] == 200


def test_compute_hw3_summary_detects_regenerated_ids_and_preserves_incomplete_outcome():
    summary = compute_hw3_summary(
        records=25,
        completed_records=20,
        outcome="incomplete (20/25)",
        job_ids=["j1", "j2"],
        peak_parallel_jobs=1,
        actual_wall_min=15.0,
        gpu_cost_usd=0.25,
        judge_cost_usd=0.01,
        accepted_illustrations=18,
        reviewed_illustrations=20,
        completed_before_interruption=["k01", "k02", "k03"],
        generated_on_resume=["k03", "k04", "k05"],
    )
    assert summary["regenerated_count"] == 1
    assert summary["outcome"] == "incomplete (20/25)"


def test_verify_fingerprints_unchanged_passes_and_raises_on_tamper():
    before = {
        "k01": {"sha256": "aaa", "key": "x/k01.png"},
        "k02": {"sha256": "bbb", "key": "x/k02.png"},
    }
    after_ok = {
        "k01": {"sha256": "aaa", "key": "x/k01.png"},
        "k02": {"sha256": "bbb", "key": "x/k02.png"},
    }
    assert verify_fingerprints_unchanged(before, after_ok) is True

    after_modified = {
        "k01": {"sha256": "aaa", "key": "x/k01.png"},
        "k02": {"sha256": "ccc", "key": "x/k02.png"},
    }
    with pytest.raises(ValueError, match="k02"):
        verify_fingerprints_unchanged(before, after_modified)

    after_missing = {"k01": {"sha256": "aaa", "key": "x/k01.png"}}
    with pytest.raises(ValueError, match="k02"):
        verify_fingerprints_unchanged(before, after_missing)


def test_build_gemma_user_messages_uses_single_user_role_without_system():
    msgs = build_gemma_user_messages("Instrucciones del juez", "Must show: mug", "AAAA")
    assert len(msgs) == 1
    assert msgs[0]["role"] == "user"
    assert all(m["role"] != "system" for m in msgs)
    parts = msgs[0]["content"]
    assert parts[0]["type"] == "text"
    assert "Instrucciones del juez" in parts[0]["text"]
    assert "Must show: mug" in parts[0]["text"]
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,AAAA"


def test_build_job_create_args_includes_all_safety_and_batch_flags(tmp_path):
    shard = tmp_path / "group-01.csv"
    shard.write_text("id\nk01\n", encoding="utf-8")

    args = build_job_create_args(
        project_id="proj-example",
        job_name="hw3-group-01",
        shard_path=shard,
        num_orders=25,
        bucket_id="bucket-example",
        region="eu-north1",
        out_prefix="runs/hw3/demo/group-01",
        timeout="1h",
    )

    assert "--preemptible" in args
    assert "--follows-spot-price" in args
    assert args[args.index("--restart-policy") + 1] == "never"
    assert args[args.index("--timeout") + 1] == "1h"
    assert args[args.index("--inject-file") + 1] == f"{shard}:/inputs/kids.csv"
    assert args[args.index("--volume") + 1] == "bucket-example:/data:rw"
    worker_args = args[args.index("--args") + 1]
    assert "--step text --step illustration" in worker_args
    assert "--n 25" in worker_args
    assert "--out /data/runs/hw3/demo/group-01" in worker_args
