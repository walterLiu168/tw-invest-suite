"""Retry the daily certified release after late upstream data lands.

This is an idempotent recovery entrypoint for the 06:00 nightly-health run.
It never fabricates a marker: run_daily.ps1 must complete its normal
pipeline_state.complete gate, and publish_verified_sites.ps1 must verify both
sites and final postflight before this process returns success.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess
import sys

import db_client as db
from market_calendar import expected_session, is_session
import pipeline_state as ps


RUNTIME = Path(__file__).resolve().parent
RUN_DAILY = RUNTIME / "run_daily.ps1"
PUBLISH = RUNTIME / "publish_verified_sites.ps1"
MARKER = RUNTIME / "_debug" / "last_completed.json"
PUBLICATION = RUNTIME / "_debug" / "publication_result.json"
MAINTENANCE = RUNTIME / "_debug" / "maintenance_fetch.json"
STATE = RUNTIME / "_debug" / "pipeline_run.json"


def latest_data_date() -> str | None:
    with db.get_cursor() as cursor:
        cursor.execute("SELECT MAX(Date) AS data_date FROM daily_data2_full")
        row = cursor.fetchone() or {}
    value = row.get("data_date") if isinstance(row, dict) else row[0]
    return str(value) if value else None


def read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def artifacts_intact(marker: dict) -> bool:
    """Do the certified artifacts still match the hashes the marker recorded?

    Without this, a nightly that rewrote the artifacts and then failed to
    certify leaves a certified marker pointing at files that no longer match.
    The receipts all still agree with each other, so the catch-up reported
    ALREADY_CERTIFIED for two days while 1,978 artifacts had drifted.  The
    chain audit sees the drift; this is what makes the catch-up act on it.
    """
    artifacts = marker.get("artifacts") or []
    if not artifacts:
        return False
    for item in artifacts:
        if not isinstance(item, dict):
            return False
        path = Path(str(item.get("abs_path") or ""))
        if not path.is_file():
            return False
        try:
            if ps.sha256(path) != item.get("sha256"):
                return False
        except OSError:
            return False
    return True


def sources_unchanged(marker: dict) -> bool:
    """Do the certified sources still hash to what the marker recorded?

    A marker whose sources changed no longer certifies the artifacts on disk:
    the release was produced by different code than the one that is there now.
    The catch-up has to rebuild instead of trusting it.
    """
    recorded = marker.get("source_hashes")
    if not isinstance(recorded, dict) or not recorded:
        return False
    try:
        return ps.source_hashes() == recorded
    except (OSError, ValueError):
        return False


def certification_valid(data_date: str) -> bool:
    """Is there a valid certification for this data date?

    Certification and publication are two different questions.  Answering both
    with one predicate made the catch-up rebuild the whole nightly every time
    the release receipt did not match the marker yet.  That happened at 22:30
    and 23:30 every night, so each night burned two extra 40-minute nightlies
    and the second one replaced the state that the 22:50 publisher was about
    to verify - which is why that publisher failed with rc=1.
    """
    marker = read_json(MARKER)
    return bool(
        marker.get("marker_version") == "D056-3"
        and marker.get("status") == "ok"
        and marker.get("data_date") == data_date
        and marker.get("nightly_id")
        and ps.maintenance_claim_holds(marker, read_json(MAINTENANCE))
        and artifacts_intact(marker)
        and sources_unchanged(marker)
    )


def release_published(marker: dict, data_date: str) -> bool:
    """Is the certified release already out on both sites?"""
    publication = read_json(PUBLICATION)
    return bool(
        publication.get("nightly_id") == marker.get("nightly_id")
        and publication.get("data_date") == data_date
        and publication.get("status") == "verified"
        and publication.get("report_status") == "verified"
        and publication.get("postflight_exit") == 0
    )


def certified_for(data_date: str) -> bool:
    """Strict answer: certified for this date and already published."""
    marker = read_json(MARKER)
    return certification_valid(data_date) and release_published(marker, data_date)


def owner_running() -> bool:
    state = read_json(STATE)
    return state.get("status") == "running" and ps.owner_running(state)


def expected_catchup_date(today: date | None = None) -> str:
    today = today or date.today()
    return expected_session(today - timedelta(days=1))


def run_powershell(script: Path, *extra_args: str) -> int:
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *extra_args],
        cwd=str(RUNTIME),
        timeout=240 * 60,
    )
    return int(result.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(description="Retry a late daily certified release.")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()

    data_date = latest_data_date()
    target = expected_catchup_date()
    result = {"target_date": target, "latest_data_date": data_date}
    if not data_date or data_date != target or not is_session(date.fromisoformat(target)):
        result["status"] = "WAITING_FOR_LANDED_SESSION"
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if certification_valid(data_date):
        marker = read_json(MARKER)
        result["nightly_id"] = marker.get("nightly_id")
        if release_published(marker, data_date):
            result["status"] = "ALREADY_CERTIFIED"
        else:
            # The certification is good but the release is not out yet.  Do not
            # rebuild: a fresh nightly would replace the certified marker and
            # invalidate the artifacts the publisher is about to ship.  The
            # scheduled publisher and the hourly guard own the publish step.
            result["status"] = "CERTIFIED_PUBLISH_PENDING"
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if owner_running():
        result["status"] = "NIGHTLY_ALREADY_RUNNING"
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.check_only:
        result["status"] = "READY_FOR_CATCHUP"
        print(json.dumps(result, ensure_ascii=False))
        return 0

    # A retry must refresh the valuation receipt for this new nightly_id.
    # Without -Force, a fresh cache can leave the previous nightly's receipt
    # in place and finalize_inputs correctly rejects the run.
    result["run_daily_exit"] = run_powershell(RUN_DAILY, "-Force")
    if result["run_daily_exit"] != 0:
        result["status"] = "NIGHTLY_FAILED"
        print(json.dumps(result, ensure_ascii=False))
        return result["run_daily_exit"] or 1
    result["publish_exit"] = run_powershell(PUBLISH)
    result["status"] = "CERTIFIED_AND_PUBLISHED" if result["publish_exit"] == 0 else "PUBLISH_FAILED"
    print(json.dumps(result, ensure_ascii=False))
    return result["publish_exit"]


if __name__ == "__main__":
    sys.exit(main())
