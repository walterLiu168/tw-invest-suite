# -*- coding: utf-8 -*-
"""Build the AI ledger research artifact and keep its own metadata honest.

This is the ONE script that writes `scripts/ai_ledger_extra_stats.json`, and
it enforces two rules that used to live in people's heads:

  1. The top-level `generated_at` is the moment of the LAST measurement in the
     artifact.  It can never be older than any timestamp inside the artifact.
     (The D064 block was measured at 04:47 while the top level still said
     04:09, so a reader of the page believed the whole artifact was older
     than its newest content.)
  2. The top-level `label` is DERIVED from the content, not typed in.  A
     builder that adds a measurement block has to add its label token, and the
     write fails if the derived label does not match what is stored.

It also refuses to change a published number silently: the new block must
match the previous one cell for cell unless `--allow-numbers-to-change` is
given, because the artifact is published to the page.

The blocks it builds:

  exdiv_adjusted_check  the D064 test: the realised-trade distribution measured
                        on the repaired raw prices and on the forward-adjusted
                        prices (scripts/_debug/_realised_trade_test.py)
  tail_t_correction     the two naive t values the page prints, reproduced and
                        then corrected (scripts/_debug/_tail_t_correction.py)
  exdiv_event_table     the ex-dividend events of the whole database, counted
                        by date, plus the research population's own event list
                        (scripts/_debug/_exdiv_event_table.py)

Usage
    python -X utf8 scripts/build_ai_ledger_extra_stats.py
    python -X utf8 scripts/build_ai_ledger_extra_stats.py --allow-numbers-to-change

Inputs (the ones in scripts/_debug/ are not version controlled):
    _realised_trade_test.py       the realised-trade measurement (upstream)
    _tail_t_correction.py         the t correction measurement (upstream)
    _exdiv_event_table.py         the ex-dividend event table (upstream)
    _price_matrix.json            repaired raw closes
    _price_matrix_adj.json        forward-adjusted closes
    _price_matrix_meta.json       provenance of the raw matrix
    _price_matrix_adj_meta.json   provenance of the adjusted matrix
    _market_curve_v2.json         the equal-weight market curve (the horizon clock)
    _twii.json                    the TAIEX series
    _history_picks/               the frozen published picks
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEBUG = REPO / "scripts" / "_debug"
ARTIFACT = REPO / "scripts" / "ai_ledger_extra_stats.json"
UPSTREAM = DEBUG / "_realised_trade_test.py"
TAIL_SCRIPT = DEBUG / "_tail_t_correction.py"
EXDIV_SCRIPT = DEBUG / "_exdiv_event_table.py"
MATRIX_RAW = DEBUG / "_price_matrix.json"
MATRIX_ADJ = DEBUG / "_price_matrix_adj.json"
META_RAW = DEBUG / "_price_matrix_meta.json"
META_ADJ = DEBUG / "_price_matrix_adj_meta.json"
PYTHON = sys.executable

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")

# The label is derived from the content through this table.  A measurement
# block that is not listed here cannot be added without breaking the write.
LABEL_TOKENS = (
    ("post_repair", ("price_sanity_verdict", "price_snapshot", "event_study")),
    ("position_count", ("position_count",)),
    ("exdiv_adjusted", ("exdiv_adjusted_check",)),
    ("tail_t_correction", ("tail_t_correction",)),
    ("exdiv_event_table", ("exdiv_event_table",)),
)


def derived_label(artifact: dict) -> str:
    return "+".join(token for token, keys in LABEL_TOKENS
                    if any(key in artifact for key in keys))


def timestamps_in(node, path="", out=None):
    """Every ISO timestamp inside a structure, as (path, value)."""
    if out is None:
        out = []
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and ISO.match(value):
                out.append((path + "." + key, value))
            else:
                timestamps_in(value, path + "." + key, out)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            timestamps_in(value, "%s[%d]" % (path, i), out)
    return out


def measure(tmp: Path, label: str, matrix: Path) -> dict:
    """Run the upstream realised-trade test once on one price set."""
    env = dict(os.environ)
    env["PRICE_MATRIX"] = str(matrix)
    env["RESULT_OUT"] = str(tmp / ("_realised_trade_test_%s.json" % label))
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([PYTHON, "-X", "utf8", str(UPSTREAM)], env=env,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if proc.returncode != 0:
        raise SystemExit("the %s measurement failed:\n%s\n%s"
                         % (label, proc.stdout[-2000:], proc.stderr[-2000:]))
    return json.loads((tmp / ("_realised_trade_test_%s.json" % label))
                      .read_text(encoding="utf-8"))


def run_upstream(script: Path, tmp: Path, label: str, env_extra: dict) -> dict:
    """Run one of the upstream measurements and read its result file."""
    out = tmp / ("%s.json" % label)
    env = dict(os.environ)
    env["RESULT_OUT"] = str(out)
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(env_extra)
    proc = subprocess.run([PYTHON, "-X", "utf8", str(script)], env=env,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if proc.returncode != 0:
        raise SystemExit("the %s measurement failed:\n%s\n%s"
                         % (label, proc.stdout[-3000:], proc.stderr[-3000:]))
    return json.loads(out.read_text(encoding="utf-8"))


def build_block(raw: dict, adj: dict, raw_meta: dict, adj_meta: dict,
                measured_at: str) -> dict:
    rows = []
    for key in sorted(k for k in raw
                      if isinstance(raw.get(k), dict) and "trade_stats" in raw[k]):
        r = raw[key]["trade_stats"]
        a = adj[key]["trade_stats"]
        rows.append({
            "config": key,
            "trades_raw": raw[key].get("trades"),
            "trades_adjusted": adj[key].get("trades"),
            "raw_trimmed_mean": r["trim5"],
            "raw_t": r["t"],
            "raw_median": r["median"],
            "adjusted_trimmed_mean": a["trim5"],
            "adjusted_t": a["t"],
            "adjusted_median": a["median"],
            "adjusted_top1_share": a.get("top1"),
            "raw_2022": (raw[key].get("per_year") or {}).get("2022"),
            "adjusted_2022": (adj[key].get("per_year") or {}).get("2022"),
            "raw_per_year": raw[key].get("per_year"),
            "adjusted_per_year": adj[key].get("per_year"),
        })
    if not rows:
        raise SystemExit("the measurement produced no configurations")
    n24 = next((r for r in rows if r["config"] == "score_N24_H20_E0.50"), None)
    if n24 is None:
        raise SystemExit("the measurement is missing score_N24_H20_E0.50")

    # Each result carries the fingerprint of the price set it used, so the
    # block can name the exact input of every column.
    fp_raw = (raw.get("price_matrix") or {})
    fp_adj = (adj.get("price_matrix") or {})
    if fp_raw.get("sha256") and raw_meta.get("sha256_of_matrix"):
        if fp_raw["sha256"] != raw_meta["sha256_of_matrix"]:
            raise SystemExit("the raw price matrix moved under us: %s != %s"
                             % (fp_raw["sha256"], raw_meta["sha256_of_matrix"]))

    delta = (n24["adjusted_trimmed_mean"] - n24["raw_trimmed_mean"]) * 100.0
    return {
        "what": ("the realised-trade distribution measured twice: once on the repaired "
                 "raw prices, once on the forward-adjusted prices built from them.  "
                 "This is the D064 test, independently reproduced (every cell matched "
                 "the published table exactly)."),
        "why_it_matters": ("the unadjusted-dividend bias is real and is disclosed on the "
                           "page, but it is not why the strategy fails: after the "
                           "adjustment 2022 still loses and the trimmed per-trade "
                           "return is still not significant."),
        "measured_at": measured_at,
        "measured_by": ("scripts/build_ai_ledger_extra_stats.py (runs "
                        "scripts/_debug/_realised_trade_test.py twice - raw and "
                        "forward-adjusted - with RESULT_OUT, so each result carries "
                        "the sha256 of the price set it used; the coordinator's own "
                        "result files are not overwritten)"),
        "method_caveat": ("this test uses the research simulator (clipped prices, a "
                          "minimum holding period before a name can be dropped out), "
                          "whose entry rule is a VARIANT of the live rule; the page's "
                          "own numbers are the production engine's, measured over the "
                          "equal-exposure grid (see position_count).  These numbers are "
                          "not the live rule's numbers."),
        "price_set_raw": {
            "file": "scripts/_debug/_price_matrix.json",
            "sha256_of_matrix": fp_raw.get("sha256") or raw_meta.get("sha256_of_matrix"),
            "source_table": raw_meta.get("source_table"),
            "tickers": raw_meta.get("universe_tickers"),
            "rows": raw_meta.get("rows"),
            "date_min": raw_meta.get("date_min"),
            "date_max": raw_meta.get("date_max"),
            "written_at": raw_meta.get("written_at"),
        },
        "price_set_adjusted": {
            "file": "scripts/_debug/_price_matrix_adj.json",
            "sha256_of_matrix": fp_adj.get("sha256"),
            "bytes": fp_adj.get("bytes"),
            "source": adj_meta.get("source"),
            "tickers": adj_meta.get("tickers"),
            "rows": adj_meta.get("rows"),
            "adjusted_rows": adj_meta.get("adjusted_rows"),
            "ex_events": adj_meta.get("ex_events"),
        },
        "rows": rows,
        "headline": {
            "score_N24_H20_E0.50_raw_trimmed_mean": n24["raw_trimmed_mean"],
            "score_N24_H20_E0.50_adjusted_trimmed_mean": n24["adjusted_trimmed_mean"],
            "score_N24_H20_E0.50_raw_t": n24["raw_t"],
            "score_N24_H20_E0.50_adjusted_t": n24["adjusted_t"],
            "score_N24_H20_E0.50_raw_2022": n24["raw_2022"],
            "score_N24_H20_E0.50_adjusted_2022": n24["adjusted_2022"],
            "exdiv_bias_value_per_trade_pp": delta,
            "adjusted_2022_still_negative": (n24["adjusted_2022"] or 0) < 0,
            "adjusted_trimmed_t_significant": abs(n24["adjusted_t"]) > 3,
        },
        "not_on_the_page_yet": ("the page does not print these numbers: they belong to "
                                "the research simulator, not to the production engine, "
                                "and the page's own answer to the same question is the "
                                "equal-exposure grid in position_count (0 of 64 "
                                "configurations pass).  This block keeps the "
                                "reproduction auditable."),
    }


# ---------------------------------------------------------------- the t block

def published_event_study_t(artifact: dict):
    """The signal-level t the page printed (the 20-day row of event_study)."""
    for row in (artifact.get("event_study") or {}).get("horizons") or []:
        if int(row.get("days") or 0) == 20:
            return row.get("t")
    return None


def build_tail_block(tail: dict, artifact: dict, measured_at: str) -> dict:
    """The two naive t values the page prints, reproduced and corrected."""
    live = tail.get("live_rule") or {}
    signal = tail.get("event_study") or {}
    if not live or not signal:
        raise SystemExit("the tail correction measurement is missing a part")
    if not live.get("reproduces_published") or not signal.get("reproduces_published"):
        raise SystemExit("the tail correction measurement did not reproduce the "
                         "published naive t values; nothing is written")

    # the published values, as the artifact itself carries them
    lr = artifact.get("live_rule_tail_test") or {}
    published_live_t = lr.get("t")
    published_signal_t = published_event_study_t(artifact)
    if published_live_t is not None and abs(live["reproduced_naive_t"] - published_live_t) > 1e-9:
        raise SystemExit("the reproduced live-rule t (%r) is not the published one (%r)"
                         % (live.get("reproduced_naive_t"), published_live_t))
    if (published_signal_t is not None
            and abs(signal["reproduced_t"] - published_signal_t) > 0.005):
        raise SystemExit("the reproduced signal-level t (%r) is not the published one (%r)"
                         % (signal.get("reproduced_t"), published_signal_t))

    return {
        "what": ("the two t values the page prints, measured again on the same series "
                 "and then corrected.  Both published numbers are NAIVE: the 20-session "
                 "forward windows overlap by 19 of 20 days, so treating them as "
                 "independent observations understates the standard error."),
        "why_it_matters": ("a reader of the page who sees t=-2.71 reads it as "
                           "significant and t=+4.07 as very significant.  On the same "
                           "samples the corrected values are -0.64 (Newey-West) and "
                           "+1.52, and the live rule's own test window flips sign "
                           "(naive +2.92, non-overlapping -0.21).  The verdict does not "
                           "change - the strategy still fails - but the strength of the "
                           "claim has to change with it."),
        "measured_at": measured_at,
        "measured_by": tail.get("measured_by"),
        "method_caveat": ("the correction does not make the strategy good or bad; it "
                          "makes the published t comparable to the population it was "
                          "drawn from.  The page must print the naive value AND the "
                          "corrected one with its method name, and the population each "
                          "one was measured on."),
        "inputs": tail.get("inputs"),
        "conventions": tail.get("conventions"),
        "live_rule": live,
        "event_study": signal,
        "how_the_page_has_to_print_it": [
            "the naive t (what the page prints today) - unchanged, it is the published number",
            "the corrected value, with the method's name (date-clustered / Newey-West lag 19 / non-overlapping)",
            "the population the t was measured on (the events, the dates, the horizon)",
            "the fit/test split, because the live rule's sign flips between the two windows",
        ],
    }


# ----------------------------------------------------------- the ex-div block

def build_exdiv_table_block(table: dict, artifact: dict, measured_at: str) -> dict:
    """The ex-dividend events of the whole database, counted by date."""
    counts = table.get("date_counts") or {}
    research = table.get("research_population") or {}
    if not counts or not research:
        raise SystemExit("the ex-dividend event table is empty")

    # the independent measurement has to agree with the published one
    published = ((artifact.get("exdiv") or {}).get("long_universe") or {})
    cross = {
        "events": (published.get("events"), research.get("events")),
        "tickers_with_events": (published.get("tickers"), research.get("tickers_with_events")),
        "stop_events": (published.get("stop_events"), research.get("stop_events")),
        "raw_return_sum_pct": (published.get("raw_return_sum_pct"),
                               research.get("raw_return_sum_pct")),
        "stop_return_sum_pct": (published.get("stop_return_sum_pct"),
                                research.get("stop_return_sum_pct")),
        "worst_raw_pct": (published.get("worst_raw_pct"), research.get("worst_raw_pct")),
    }
    mismatch = {k: v for k, v in cross.items()
                if v[0] is not None and v[1] is not None and v[0] != v[1]}
    if mismatch:
        raise SystemExit("the fresh ex-dividend measurement disagrees with the "
                         "published one: %s" % json.dumps(mismatch, ensure_ascii=False))

    total_from_counts = sum(int(v) for v in counts.values())
    if total_from_counts != int(table.get("events_total") or 0):
        raise SystemExit("the per-date table does not add up: %d vs %s"
                         % (total_from_counts, table.get("events_total")))

    return {
        "what": ("every ex-dividend session the database carries, counted by date, plus "
                 "the research population's own event list.  The table is WINDOW-FREE on "
                 "purpose: the page counts inside its own window instead of quoting a "
                 "window that was written down once and went stale."),
        "why_it_matters": ("the account's returns are computed on raw closes, so an "
                           "ex-rights session books a loss that never happened.  The "
                           "page has to say how many of them are inside the window it is "
                           "describing - and that number has to follow the account, not "
                           "a date range typed into the artifact."),
        "measured_at": measured_at,
        "measured_by": table.get("measured_by"),
        "source_table": table.get("source_table"),
        "source_flag": table.get("source_flag"),
        "stop_threshold_pct": table.get("stop_threshold_pct"),
        "universe": table.get("universe"),
        "events_total": table.get("events_total"),
        "dates_total": table.get("dates_total"),
        "date_min": min(counts) if counts else None,
        "date_max": max(counts) if counts else None,
        "date_counts": counts,
        "research_population": research,
        "cross_check_against_the_published_block": {
            "published": {k: v[0] for k, v in cross.items()},
            "measured": {k: v[1] for k, v in cross.items()},
            "agrees": not mismatch,
        },
        "how_the_page_has_to_use_it": [
            "the window label comes from the payload (the account's own start and end date)",
            "the count inside that window is the sum of date_counts over the window",
            "the account's own subset is measured at build time from the database; when "
            "it is not measured the page says so instead of printing a stale number",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-numbers-to-change", action="store_true",
                        help="permit the measured numbers to differ from the "
                             "published ones (use when a price repair moved them)")
    args = parser.parse_args()

    for path in (UPSTREAM, TAIL_SCRIPT, EXDIV_SCRIPT, MATRIX_RAW, MATRIX_ADJ,
                 META_RAW, META_ADJ, ARTIFACT):
        if not path.is_file():
            raise SystemExit("missing input: %s" % path)

    raw_meta = json.loads(META_RAW.read_text(encoding="utf-8"))
    adj_meta = json.loads(META_ADJ.read_text(encoding="utf-8"))
    previous = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    previous_block = previous.get("exdiv_adjusted_check") or {}

    tmp = Path(tempfile.mkdtemp(prefix="ai_ledger_artifact_"))
    try:
        print("measuring: raw prices ...", flush=True)
        raw = measure(tmp, "raw", MATRIX_RAW)
        print("measuring: forward-adjusted prices ...", flush=True)
        adj = measure(tmp, "adjusted", MATRIX_ADJ)
        print("measuring: the t correction ...", flush=True)
        repro_live_t = (previous.get("live_rule_tail_test") or {}).get("t")
        repro_event_t = published_event_study_t(previous)
        tail_env = {}
        if repro_live_t is not None:
            tail_env["REPRO_LIVE_T"] = repr(float(repro_live_t))
        if repro_event_t is not None:
            tail_env["REPRO_EVENT_T"] = repr(float(repro_event_t))
        tail = run_upstream(TAIL_SCRIPT, tmp, "_tail_t_correction", tail_env)
        print("measuring: the ex-dividend event table ...", flush=True)
        exdiv = run_upstream(EXDIV_SCRIPT, tmp, "_exdiv_event_table", {})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    measured_at = datetime.now().isoformat()
    block = build_block(raw, adj, raw_meta, adj_meta, measured_at)
    tail_block = build_tail_block(tail, previous, measured_at)
    exdiv_block = build_exdiv_table_block(exdiv, previous, measured_at)

    # ---- the published numbers may not move silently
    if previous_block and not args.allow_numbers_to_change:
        for key in ("rows", "headline"):
            before = previous_block.get(key)
            after = block.get(key)
            if before != after:
                raise SystemExit(
                    "the measurement produced different %s than the published "
                    "artifact.  That is only allowed after a price repair: re-run "
                    "with --allow-numbers-to-change and say so in the commit "
                    "message." % key)

    artifact = dict(previous)
    artifact["exdiv_adjusted_check"] = block
    artifact["tail_t_correction"] = tail_block
    artifact["exdiv_event_table"] = exdiv_block
    # ---- rule 1: the artifact is as old as its newest measurement
    artifact["generated_at"] = measured_at
    # ---- rule 2: the label is derived from the content
    artifact["label"] = derived_label(artifact)

    text = json.dumps(artifact, ensure_ascii=False, indent=1, sort_keys=False)
    fd, tmp_name = tempfile.mkstemp(dir=str(ARTIFACT.parent), suffix=".tmp")
    os.close(fd)
    try:
        with io.open(tmp_name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        shutil.copyfile(tmp_name, str(ARTIFACT))
    finally:
        try:
            os.remove(tmp_name)
        except OSError:
            pass

    # ---- the write itself has to be clean
    blob = ARTIFACT.read_bytes()
    assert not blob.startswith(b"\xef\xbb\xbf"), "BOM must not be there"
    assert b"\r\n" not in blob, "CRLF must not be there"
    check = json.loads(ARTIFACT.read_text(encoding="utf-8"))

    # ---- rule 1, verified on the file that was just written
    stamps = timestamps_in(check)
    newest = max(value for _, value in stamps)
    if check["generated_at"] < newest:
        raise SystemExit("generated_at (%s) is older than the newest measurement "
                         "inside the artifact (%s)" % (check["generated_at"], newest))
    # ---- rule 2, verified on the file that was just written
    if check["label"] != derived_label(check):
        raise SystemExit("the stored label (%r) is not the derived one (%r)"
                         % (check["label"], derived_label(check)))
    if not check["exdiv_adjusted_check"]["rows"]:
        raise SystemExit("the block did not survive the write")

    # ---- the new blocks have to survive the write and agree with themselves
    tl = check.get("tail_t_correction") or {}
    live = tl.get("live_rule") or {}
    signal = tl.get("event_study") or {}
    if not live.get("reproduces_published") or not signal.get("reproduces_published"):
        raise SystemExit("the t block did not survive the write")
    published_live_t = (check.get("live_rule_tail_test") or {}).get("t")
    if published_live_t is not None and abs(live["reproduced_naive_t"] - published_live_t) > 1e-9:
        raise SystemExit("the t block does not reproduce the published live-rule t")
    published_signal_t = published_event_study_t(check)
    if (published_signal_t is not None
            and abs(signal["reproduced_t"] - published_signal_t) > 0.005):
        raise SystemExit("the t block does not reproduce the published signal-level t")
    xt = check.get("exdiv_event_table") or {}
    if sum(int(v) for v in (xt.get("date_counts") or {}).values()) != xt.get("events_total"):
        raise SystemExit("the ex-dividend table did not survive the write")
    if not (xt.get("cross_check_against_the_published_block") or {}).get("agrees"):
        raise SystemExit("the ex-dividend measurement does not agree with the published block")

    n24 = check["exdiv_adjusted_check"]["headline"]
    print("artifact written: %d bytes, %d top-level keys" % (len(blob), len(check)))
    print("generated_at = %s (newest timestamp inside = %s)" % (check["generated_at"], newest))
    print("label        = %s (derived)" % check["label"])
    print("D064: raw %+.3f%% (t=%+.2f) -> adjusted %+.3f%% (t=%+.2f), 2022 %+.2f%% -> "
          "%+.2f%%, bias value %+.3f pp/trade"
          % (n24["score_N24_H20_E0.50_raw_trimmed_mean"] * 100, n24["score_N24_H20_E0.50_raw_t"],
             n24["score_N24_H20_E0.50_adjusted_trimmed_mean"] * 100, n24["score_N24_H20_E0.50_adjusted_t"],
             (n24["score_N24_H20_E0.50_raw_2022"] or 0) * 100,
             (n24["score_N24_H20_E0.50_adjusted_2022"] or 0) * 100,
             n24["exdiv_bias_value_per_trade_pp"]))
    print("t correction: live rule naive %+.3f -> clustered %+.3f / NW %+.3f / nonovl %+.3f"
          % (live["reproduced_naive_t"], live["cluster_robust_t"],
             live["newey_west_t"], live["nonoverlap_t"]))
    print("t correction: signal   naive %+.3f -> clustered %+.3f / NW %+.3f / nonovl %+.3f"
          % (signal["reproduced_t"], signal["cluster_robust_t"],
             signal["newey_west_t"], signal["nonoverlap_t"]))
    print("ex-dividend table: %s events over %s dates (%s..%s); research population %s events"
          % (xt["events_total"], xt["dates_total"], xt["date_min"], xt["date_max"],
             (xt.get("research_population") or {}).get("events")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
