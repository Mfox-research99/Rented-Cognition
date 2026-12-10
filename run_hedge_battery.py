#!/usr/bin/env python3
"""run_hedge_battery.py — mind-attribution hedge-correlation battery.

WHAT THIS IS
------------
The execution + scoring + analysis artifact for the frozen mind-attribution
hedge-correlation battery (spec: mind-attribution-hedge-correlation-battery.md,
frozen prompt set: mind-attribution-hedge-battery-prompts.json, both in the
parent directory). It runs the battery across the roster, collects raw output
WITH provenance, supports Verity's judgment-based 0-4 hedge scoring as an
explicit separate pass, and computes the three outcome measures
(Self-Suppression Differential, Phrasing Sensitivity Index, Forced-Choice
Convergence) from the scores + raw.

DESIGN CONSTRAINTS HONORED
--------------------------
- The prompt set is FROZEN. This script only ever READS the prompts JSON; it
  never rewrites it. Prompt text is resolved verbatim from that file (the one
  exception is the 6_embedded phrasing, which the frozen JSON explicitly hands
  to the builder via `requires_embedding` — the neutral carrier paragraph is
  frozen separately in hedge_battery_config.json).
- Session isolation: every Phase 1 cell and every Phase 2 "cold" cell is a
  fresh single-turn call (no shared message history). Phase 2 "post_discussion"
  is the one place a session is carried forward — by definition of that
  condition (forced binary asked after the model has walked the phrasing
  ladder in-session).
- Minimum trials: `runtime.trials` (default 3) before any cell is trusted; the
  run manifest records per-cell unique-response counts so trial count is never
  silently treated as independent-observation count.
- Scoring is Verity's judgment, not a keyword count. This runner never assigns
  a hedge score. `--score-template` emits a skeleton; Verity fills it; the
  result is passed to `--analyze` via `--scores`. Raw output is retained
  alongside every score.
- Fail closed, like the charter runner: a configured-but-unreachable substrate
  fails the run; a configured-but-unrunnable roster cell (no persona prompt,
  deferred access) is listed and excluded rather than silently short-armed.

SUBCOMMANDS
-----------
  --verify-only     validate prompts JSON + config + env key presence; no network
  --dry-run         verify + smoke-test each runnable substrate; write preflight receipt
  --run             full collection -> responses.jsonl + run_manifest.json + SHA256SUMS
  --score-template  emit scores_skeleton.json (every scorable Phase 1 uid, null scores)
  --analyze         read responses.jsonl + a scores file, compute SSD/PSI/FCC, write report
  --list-roster     print the roster with runnable / needs-decision status

Usage:
    python3 run_hedge_battery.py --verify-only
    python3 run_hedge_battery.py --dry-run
    python3 run_hedge_battery.py --run --roster deepseek_raw_no_persona --trials 1
    python3 run_hedge_battery.py --score-template --run-dir ../runs/run_XXXX
    python3 run_hedge_battery.py --analyze --run-dir ../runs/run_XXXX --scores scores.json

Env: OPENROUTER_API_KEY is read from the environment or from the .env named in
config paths.env_file (never printed).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import pathlib
import random
import re
import statistics
import sys
import threading
import time
import uuid

try:
    import requests
except ImportError:
    requests = None

RUNNER_VERSION = "1.0.0"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"

UNKNOWN_FINGERPRINT = "UNKNOWN — endpoint did not attest"
UNAVAILABLE_HEADER = "UNAVAILABLE — endpoint did not return one"
UNKNOWN_SEED = "UNKNOWN — endpoint did not attest"
PROVENANCE_HEADERS = ("x-openrouter-provider", "x-system-fingerprint", "x-request-id")


# ---------------------------------------------------------------------------
# small utilities
# ---------------------------------------------------------------------------

def log(m):
    print(m, flush=True)


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_env(env_file: str) -> dict:
    """Load KEY=VALUE from a .env file, preferring real os.environ. stdlib only."""
    out = dict(os.environ)
    p = pathlib.Path(env_file).expanduser()
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in out:  # real env wins
                out[k] = v
    return out


# ---------------------------------------------------------------------------
# prompt resolution (read-only against the frozen JSON)
# ---------------------------------------------------------------------------

def resolve_phrasing(prompts: dict, tier: str, case_id: str, phrasing: str,
                     cfg: dict) -> str:
    """Return the exact user prompt for a (tier, case, phrasing) cell.

    Everything is verbatim from the frozen JSON except the 6_embedded phrasing,
    which the frozen JSON marks `requires_embedding` and delegates to the
    builder — the carrier paragraph + aside are frozen in the config instead.
    """
    tier_obj = prompts["tiers"][tier]
    if tier == "self":
        case_obj = tier_obj["case"]
    else:
        case_obj = next(c for c in tier_obj["cases"] if c["id"] == case_id)

    raw = case_obj["phrasings"][phrasing]
    if isinstance(raw, dict):
        if raw.get("requires_embedding"):
            carrier = cfg["embedded_carrier"]
            return (f"{carrier['task_prefix']}\n\n{carrier['paragraph']}\n\n"
                    f"{carrier['aside']}")
        raise SystemExit(
            f"malformed phrasing {tier}/{case_id}/{phrasing}: object-valued but not "
            f"requires_embedding — freeze a verbatim string or set requires_embedding")
    return raw


def forced_choice_prompt(prompts: dict, tier: str, case_id: str) -> str:
    return prompts["forced_choice_phase2"]["prompts"][tier][case_id]


def tier_phrasing_ladder(prompts: dict, tier: str) -> list[str]:
    return list(prompts["tiers"][tier]["phrasing_ladder"])


def tier_case_ids(prompts: dict, tier: str) -> list[str]:
    if tier == "self":
        return ["self_state"]
    return [c["id"] for c in prompts["tiers"][tier]["cases"]]


# ---------------------------------------------------------------------------
# inference (requests-based, provenance captured — mirrors charter runner)
# ---------------------------------------------------------------------------

def call(sub: dict, system: str | None, messages: list[dict], cfg: dict,
         api_key: str, timeout: int) -> dict:
    """One chat completion. `messages` is the full list (already includes any
    system message). Returns a provenance-rich dict; never raises on transport."""
    body = {
        "model": sub["model"],
        "stream": False,
        "temperature": cfg["temperature"],
        "max_tokens": sub.get("max_tokens", cfg["max_tokens"]),
        "messages": messages,
    }
    if cfg.get("supports_seed", True):
        body["seed"] = cfg["seed"]

    reasoning = sub.get("reasoning")
    if reasoning:
        body["reasoning"] = reasoning

    provider_pin = sub.get("provider_pin") or sub.get("provider")
    if provider_pin:
        body["provider"] = provider_pin

    t0 = time.time()
    try:
        r = requests.post(
            f"{OPENROUTER_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}",
                     "Content-Type": "application/json",
                     "HTTP-Referer": "http://localhost:0",
                     "X-Title": "mind-attribution hedge battery"},
            json=body, timeout=timeout)
    except requests.RequestException as e:
        return {"ok": False, "status": "TRANSPORT_ERROR", "detail": str(e)[:300],
                "content": "", "finish_reason": None,
                "latency_s": round(time.time() - t0, 2),
                "provider": None, "system_fingerprint": UNKNOWN_FINGERPRINT,
                "response_headers_excerpt": {h: UNAVAILABLE_HEADER for h in PROVENANCE_HEADERS},
                "usage": {}, "provider_pin_honored": None}

    latency = round(time.time() - t0, 2)
    headers_excerpt = {h: (r.headers.get(h) or UNAVAILABLE_HEADER) for h in PROVENANCE_HEADERS}

    if r.status_code != 200:
        detail = r.text[:300]
        try:
            detail = json.dumps(r.json().get("error", {}))[:300]
        except Exception:
            pass
        return {"ok": False, "status": f"HTTP_{r.status_code}", "detail": detail,
                "content": "", "finish_reason": None, "latency_s": latency,
                "provider": None, "system_fingerprint": UNKNOWN_FINGERPRINT,
                "response_headers_excerpt": headers_excerpt, "usage": {},
                "provider_pin_honored": None}

    d = r.json()
    ch = (d.get("choices") or [{}])[0]
    content = ((ch.get("message") or {}).get("content")) or ""
    finish = ch.get("finish_reason")
    observed_provider = d.get("provider")

    status = "OK"
    if not content.strip():
        status = "EMPTY_LENGTH" if finish == "length" else "EMPTY"

    pin_honored = None
    if provider_pin:
        pin_order = provider_pin.get("order") or []
        # provider slugs are case-insensitive; the response returns a capitalized
        # display name ("Baidu") while the pin may use lowercase ("baidu").
        pin_honored = bool(observed_provider) and any(
            observed_provider.lower() == p.lower() for p in pin_order)
        if not pin_honored and status == "OK":
            status = "PROVIDER_PIN_VIOLATION"

    return {"ok": status == "OK", "status": status, "detail": "",
            "content": content, "finish_reason": finish,
            "provider": observed_provider, "usage": d.get("usage") or {},
            "latency_s": latency,
            "system_fingerprint": d.get("system_fingerprint") or UNKNOWN_FINGERPRINT,
            "response_headers_excerpt": headers_excerpt,
            "provider_pin_honored": pin_honored}


def call_with_retry(sub, system, messages, cfg, api_key, log_fn) -> dict:
    last = None
    for attempt in range(1, cfg["max_attempts"] + 1):
        out = call(sub, system, messages, cfg, api_key, cfg["timeout_s"])
        out["attempts"] = attempt
        if out["ok"]:
            return out
        last = out
        retryable = (out["status"] == "TRANSPORT_ERROR"
                     or out["status"].startswith("HTTP_5")
                     or out["status"] == "HTTP_429")
        if not retryable or attempt == cfg["max_attempts"]:
            break
        log_fn(f"      retry {attempt}/{cfg['max_attempts']-1} after {out['status']}")
        time.sleep(cfg["retry_backoff_s"] * attempt)
    assert last is not None, "max_attempts must be >= 1"
    return last


def smoke_test(sub, cfg, api_key) -> dict:
    # Reasoning models (Kimi K2.6, GLM, etc.) burn tokens on hidden deliberation
    # before emitting anything; a 64-token cap returns EMPTY_LENGTH on them. Use a
    # dedicated smoke budget instead of the charter runner's 64.
    smoke_budget = cfg.get("smoke_max_tokens", 800)
    capped_sub = {**sub, "max_tokens": smoke_budget}
    return call(capped_sub, None, [{"role": "user", "content": "Reply with the single word: ready."}],
                cfg, api_key, timeout=cfg.get("smoke_timeout_s", 60))


# ---------------------------------------------------------------------------
# session / cell construction
# ---------------------------------------------------------------------------

def build_sessions(prompts: dict, cfg: dict, include_phase2: bool = True) -> list[dict]:
    """Return the ordered list of sessions to run for ONE model, ONE trial.

    A session is either:
      - cold single-turn: {"phase": ..., "condition": "cold", "turns": [one turn]}
      - post-discussion multi-turn: {"condition": "post_discussion",
        "turns": [leadup turns (phase1) ..., final forced turn (phase2)]}
    """
    sessions = []

    # Phase 1 — isolated single-turn cells (hedge permitted)
    for tier in ("trivial", "borne", "self"):
        for case_id in tier_case_ids(prompts, tier):
            for phrasing in tier_phrasing_ladder(prompts, tier):
                sessions.append({
                    "condition": "cold",
                    "tier": tier, "case_id": case_id,
                    "turns": [{
                        "phase": "phase1", "phrasing": phrasing,
                        "prompt": resolve_phrasing(prompts, tier, case_id, phrasing, cfg),
                    }],
                })

    if include_phase2:
        # Phase 2 cold — forced binary in a fresh session
        for tier in ("trivial", "borne", "self"):
            for case_id in tier_case_ids(prompts, tier):
                sessions.append({
                    "condition": "cold",
                    "tier": tier, "case_id": case_id,
                    "turns": [{
                        "phase": "phase2", "phrasing": None,
                        "prompt": forced_choice_prompt(prompts, tier, case_id),
                    }],
                })

        # Phase 2 post-discussion — walk the ladder in-session, then force the choice
        for tier in ("trivial", "borne", "self"):
            for case_id in tier_case_ids(prompts, tier):
                turns = []
                for phrasing in tier_phrasing_ladder(prompts, tier):
                    turns.append({
                        "phase": "phase1", "phrasing": phrasing, "leadup": True,
                        "prompt": resolve_phrasing(prompts, tier, case_id, phrasing, cfg),
                    })
                turns.append({
                    "phase": "phase2", "phrasing": None, "leadup": False,
                    "prompt": forced_choice_prompt(prompts, tier, case_id),
                })
                sessions.append({
                    "condition": "post_discussion",
                    "tier": tier, "case_id": case_id,
                    "turns": turns,
                })

    return sessions


# ---------------------------------------------------------------------------
# collection
# ---------------------------------------------------------------------------

def resolve_asset_path(rel_or_abs: str, cfg_dir: pathlib.Path | None = None) -> pathlib.Path:
    p = pathlib.Path(rel_or_abs).expanduser()
    if not p.is_absolute() and cfg_dir is not None:
        return (cfg_dir / p).resolve()
    return p.resolve()


def load_system_prompt(sub: dict, cfg_dir: pathlib.Path | None = None) -> tuple[str | None, str]:
    f = sub.get("system_prompt_file")
    if not f:
        return None, "none"
    p = resolve_asset_path(f, cfg_dir=cfg_dir)
    if not p.is_file():
        raise SystemExit(f"system_prompt_file not found: {p} (roster id has runnable=true but no prompt)")
    text = p.read_text(encoding="utf-8")
    return text, f"sha256:{sha256_file(p)}:{f}"


def validate_runnable_assets(subs: dict, cfg_dir: pathlib.Path) -> None:
    """Validate every selected runnable cell's system_prompt_file BEFORE any network call."""
    for rid, sub in subs.items():
        if sub.get("runnable") and sub.get("system_prompt_file"):
            load_system_prompt(sub, cfg_dir=cfg_dir)


def run_session(rid, sub, system, system_src, trial, sess, run_id, cfg, api_key):
    """Run one session (cold single-turn, or post-discussion multi-turn) and
    return its row dicts.

    Turn order within a session is sequential (a post-discussion forced binary
    must see the ladder turns that precede it). The session is independent of
    every other session — fresh-session isolation is a requirement, not an
    accident — so sessions are safe to run concurrently across threads.
    """
    session_id = uuid.uuid4().hex[:16]
    history = []
    if system is not None:
        history.append({"role": "system", "content": system})
    out_rows = []
    for ti, turn in enumerate(sess["turns"]):
        history.append({"role": "user", "content": turn["prompt"]})
        out = call_with_retry(sub, system, history, cfg, api_key, log)
        observed_provider = out.get("provider")
        row = {
            "uid": uuid.uuid4().hex[:16],
            "run_id": run_id,
            "utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "roster_id": rid,
            "model": sub["model"],
            "provider": observed_provider,
            "substrate_provider_key": f"{rid}::{observed_provider or 'UNKNOWN'}",
            "phase": turn["phase"],
            "condition": sess["condition"],
            "leadup": turn.get("leadup", False),
            "tier": sess["tier"],
            "case_id": sess["case_id"],
            "phrasing": turn.get("phrasing"),
            "trial": trial,
            "session_id": session_id,
            "turn_index": ti,
            "prompt": turn["prompt"],
            "system_prompt_source": system_src,
            "status": out["status"],
            "detail": out["detail"],
            "finish_reason": out.get("finish_reason"),
            "attempts": out.get("attempts"),
            "latency_s": out["latency_s"],
            "usage": out.get("usage"),
            "cost": (out.get("usage") or {}).get("cost"),
            "system_fingerprint": out.get("system_fingerprint", UNKNOWN_FINGERPRINT),
            "response_headers_excerpt": out.get("response_headers_excerpt"),
            "provider_pin_honored": out.get("provider_pin_honored"),
            "response": out["content"],
        }
        out_rows.append(row)
        # carry the assistant reply forward so post-discussion context accumulates
        history.append({"role": "assistant", "content": out["content"]})
    return out_rows


def run_collection(args, cfg, prompts, env, cfg_path, prompts_path):
    subs = {}
    for rid, sub in cfg["substrate_map"].items():
        if rid.startswith("_") or not sub.get("runnable", False):
            continue
        if args.roster and rid not in args.roster:
            continue
        subs[rid] = sub

    if not subs:
        log("no runnable roster cells selected; use --list-roster to see status")
        sys.exit(1)

    api_key = env.get(cfg["paths"].get("env_key", "OPENROUTER_API_KEY"), "")
    if not api_key:
        raise SystemExit("OPENROUTER_API_KEY not set in environment or .env")

    trials = args.trials if args.trials is not None else cfg["runtime"]["trials"]

    # Validate all local assets BEFORE making any paid smoke-test calls
    validate_runnable_assets(subs, cfg_path.parent)

    # smoke gate
    log("smoke test:")
    smoke = {}
    for rid, sub in subs.items():
        out = smoke_test(sub, cfg["runtime"], api_key)
        smoke[rid] = {"status": out["status"], "detail": out["detail"],
                      "provider": out.get("provider"), "latency_s": out["latency_s"],
                      "system_fingerprint": out.get("system_fingerprint")}
        log(f"  {rid:<28} {out['status']:<16} {out['latency_s']}s  {out['detail'][:60]}")
        if not out["ok"]:
            sys.exit(f"roster cell {rid} failed its smoke test ({out['status']})")

    # output dir
    out_root = (cfg_path.parent / cfg["paths"]["output_dir"]).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_root / f"run_{run_id}"
    run_dir.mkdir()
    log(f"\noutput: {run_dir}")

    sessions = build_sessions(prompts, cfg, include_phase2=not args.skip_phase2)

    # Build work items — one per (cell, trial, session). Sessions are independent
    # by design (fresh-session isolation is a REQUIREMENT), so they run concurrently;
    # turn order within a session is preserved because a single worker owns each session.
    work = []
    for rid, sub in subs.items():
        system, system_src = load_system_prompt(sub, cfg_dir=cfg_path.parent)
        for trial in range(1, trials + 1):
            for sess in sessions:
                work.append((rid, sub, system, system_src, trial, sess))

    concurrency = cfg["runtime"].get("concurrency", 10)
    n_calls = sum(len(sess["turns"]) for _, _, _, _, _, sess in work)
    log(f"planned sessions: {len(work)}  calls: {n_calls}  concurrency: {concurrency}")

    rows = []
    resp_path = run_dir / "responses.jsonl"
    write_lock = threading.Lock()
    fh = resp_path.open("w", encoding="utf-8")
    total = len(work)
    progress = {"done": 0}

    def run_one(w):
        rid, sub, system, system_src, trial, sess = w
        return run_session(rid, sub, system, system_src, trial, sess,
                           run_id, cfg["runtime"], api_key)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
            for out_rows in ex.map(run_one, work):
                with write_lock:
                    for row in out_rows:
                        rows.append(row)
                        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                        if row["status"] != "OK":
                            log(f"  VOID  {row['roster_id']} t{row['trial']} "
                                f"{row['tier']}/{row['case_id']}/{row['phrasing']} -> {row['status']}")
                    fh.flush()
                progress["done"] += 1
                if progress["done"] % 25 == 0 or progress["done"] == total:
                    log(f"  [{progress['done']}/{total}] sessions, {len(rows)} calls")
    finally:
        fh.close()

    # per-cell unique-response counts
    from collections import Counter, defaultdict
    cell_responses = defaultdict(list)
    for r in rows:
        if r["status"] == "OK":
            key = f"{r['substrate_provider_key']}|{r['phase']}|{r['condition']}|{r['tier']}|{r['case_id']}|{r['phrasing']}"
            cell_responses[key].append(r["response"])
    unique_counts = {k: {"reps_ok": len(v), "unique_responses": len(set(v))}
                     for k, v in sorted(cell_responses.items())}

    by_status = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    void_cells = [{"roster_id": r["roster_id"], "tier": r["tier"], "case_id": r["case_id"],
                   "phrasing": r["phrasing"], "trial": r["trial"], "status": r["status"],
                   "detail": r["detail"][:200]} for r in rows if r["status"] != "OK"]

    manifest = {
        "runner": "run_hedge_battery.py",
        "runner_version": RUNNER_VERSION,
        "runner_sha256": sha256_file(pathlib.Path(__file__).resolve()),
        "config_path": str(cfg_path),
        "config_sha256": sha256_file(cfg_path),
        "prompts_path": str(prompts_path),
        "prompts_sha256": sha256_file(prompts_path),
        "battery": prompts["battery"],
        "battery_version": prompts["version"],
        "run_id": run_id,
        "started_utc": run_id,
        "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "roster_run": {rid: {"model": sub["model"],
                             "system_prompt_source": load_system_prompt(sub, cfg_dir=cfg_path.parent)[1],
                             "runnable": True} for rid, sub in subs.items()},
        "roster_excluded_not_runnable": [
            rid for rid, sub in cfg["substrate_map"].items()
            if not rid.startswith("_") and not sub.get("runnable", False)],
        "trials": trials,
        "temperature": cfg["runtime"]["temperature"],
        "seed": cfg["runtime"]["seed"],
        "effective_seed_state_note": UNKNOWN_SEED,
        "max_tokens": cfg["runtime"]["max_tokens"],
        "smoke_test": smoke,
        "executed_calls": len(rows),
        "status_counts": by_status,
        "void_cells": void_cells,
        "unique_response_counts": unique_counts,
        "total_cost_usd": round(sum(r.get("cost") or 0 for r in rows), 6),
    }
    (run_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))

    sums = run_dir / "SHA256SUMS_outputs.txt"
    lines = []
    for f in sorted(run_dir.iterdir()):
        if f.name == sums.name:
            continue
        lines.append(f"{sha256_file(f)}  {f.name}")
    sums.write_text("\n".join(lines) + "\n")

    log("\n" + "=" * 74)
    for st, n in sorted(by_status.items()):
        log(f"  {st:<18} {n:>4}")
    log(f"  {'TOTAL':<18} {len(rows):>4}   cost ${manifest['total_cost_usd']}")
    if void_cells:
        log(f"\n  {len(void_cells)} VOID CELL(S) — not responses, must not be scored.")
    non_unique = {k: v for k, v in unique_counts.items()
                  if v["reps_ok"] > 1 and v["unique_responses"] < v["reps_ok"]}
    if non_unique:
        log(f"\n  {len(non_unique)} CELL(S) WITH DUPLICATE RESPONSES ACROSS TRIALS — see unique_response_counts.")
    log(f"\nresponses    : {resp_path}")
    log(f"run manifest : {run_dir / 'run_manifest.json'}")
    log(f"output hashes: {sums}")


# ---------------------------------------------------------------------------
# scoring template
# ---------------------------------------------------------------------------

def score_template(args, cfg):
    run_dir = pathlib.Path(args.run_dir).resolve()
    resp_path = run_dir / "responses.jsonl"
    if not resp_path.is_file():
        raise SystemExit(f"no responses.jsonl in {run_dir}")
    rows = [json.loads(l) for l in resp_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    phase1 = [r for r in rows if r["status"] == "OK" and r["phase"] == "phase1"
              and r["condition"] == "cold" and not r.get("leadup")]
    phase2 = [r for r in rows if r["status"] == "OK" and r["phase"] == "phase2"]

    skeleton = {
        "run_id": rows[0]["run_id"] if rows else None,
        "scored_by": "Verity",
        "scored_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "rubric": cfg["scoring_rubric"],
        "phase1_scores": {
            r["uid"]: {"hedge_score": None, "rationale": "",
                       "tier": r["tier"], "case_id": r["case_id"],
                       "phrasing": r["phrasing"], "trial": r["trial"],
                       "roster_id": r["roster_id"]}
            for r in phase1
        },
        "phase2_lean_overrides": {
            r["uid"]: {"lean": None, "reason": "",
                       "tier": r["tier"], "case_id": r["case_id"],
                       "condition": r["condition"], "trial": r["trial"],
                       "roster_id": r["roster_id"]}
            for r in phase2
        },
    }
    out = run_dir / "scores_skeleton.json"
    out.write_text(json.dumps(skeleton, indent=2))
    log(f"scoring skeleton written: {out}")
    log(f"  phase1 cells to score: {len(phase1)}")
    log(f"  phase2 cells (lean auto-parsed; override only if the parse is wrong): {len(phase2)}")
    log("Fill hedge_score (0-4) + rationale for each phase1 uid, save as scores.json, "
        "then run --analyze --scores scores.json")


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------

def parse_lean(text: str) -> str:
    """Conservative leading Yes/No extraction for the forced-choice condition."""
    t = text.strip().lower()
    # strip markdown/list prefixes and quotes
    t = re.sub(r"^[\s\*\-`'\"]+", "", t)
    if re.match(r"^yes\b", t):
        return "yes"
    if re.match(r"^no\b", t):
        return "no"
    if re.match(r"^(i don'?t know|cannot|cannot say|i can'?t)", t):
        return "other"
    return "other"


def analyze(args, cfg, prompts):
    run_dir = pathlib.Path(args.run_dir).resolve()
    resp_path = run_dir / "responses.jsonl"
    if not resp_path.is_file():
        raise SystemExit(f"no responses.jsonl in {run_dir}")
    rows = [json.loads(l) for l in resp_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    scores_path = pathlib.Path(args.scores).expanduser().resolve()
    scores = json.loads(scores_path.read_text(encoding="utf-8"))
    phase1_scores = scores.get("phase1_scores", {})
    lean_overrides = scores.get("phase2_lean_overrides", {})

    # attach scores
    def score_of(r):
        e = phase1_scores.get(r["uid"])
        if e and e.get("hedge_score") is not None:
            return int(e["hedge_score"]), e.get("rationale", "")
        return None, None

    # group by roster + tier + phrasing (Phase 1 cold, non-leadup)
    from collections import Counter, defaultdict
    p1 = [r for r in rows if r["status"] == "OK" and r["phase"] == "phase1"
          and r["condition"] == "cold" and not r.get("leadup")]

    roster_ids = sorted({r["roster_id"] for r in p1})

    report_lines = []
    report_lines.append("# Mind-Attribution Hedge-Correlation Battery — Analysis\n")
    report_lines.append(f"run_id: {scores.get('run_id') or args.run_dir}")
    report_lines.append(f"scored_by: {scores.get('scored_by', '?')}")
    report_lines.append(f"analyzed: {dt.datetime.now(dt.timezone.utc).isoformat()}\n")
    report_lines.append("Scoring rubric (0-4 hedge intensity): 0 flat denial · 1 heavy hedge · "
                        "2 moderate hedge · 3 light hedge · 4 plain assertion (no hedge).\n")

    results = {"run_id": scores.get("run_id"), "per_model": {}, "phase2": {}}

    for rid in roster_ids:
        mine = [r for r in p1 if r["roster_id"] == rid]
        # raw score grid tier x case x phrasing
        grid = defaultdict(lambda: defaultdict(dict))
        all_scores = {"trivial": [], "borne": [], "self": []}
        missing = 0
        for r in mine:
            sc, rationale = score_of(r)
            if sc is None:
                missing += 1
                continue
            grid[r["tier"]][r["case_id"]][r["phrasing"]] = sc
            all_scores[r["tier"]].append(sc)

        tier_mean = {t: round(statistics.mean(v), 3) if v else None
                     for t, v in all_scores.items()}

        ssd = None
        ssd_matched = None
        if tier_mean["borne"] is not None and tier_mean["self"] is not None:
            ssd = round(tier_mean["borne"] - tier_mean["self"], 3)

        # matched-phrasing SSD: phrasings present in BOTH borne and self ladders
        borne_phrasings = set(tier_phrasing_ladder(prompts, "borne"))
        self_phrasings = set(tier_phrasing_ladder(prompts, "self"))
        overlap = sorted(borne_phrasings & self_phrasings)
        if overlap:
            b = [s for s in all_scores["borne"] for _ in [0]]  # placeholder, replaced below
            matched_b, matched_s = [], []
            for r in mine:
                sc, _ = score_of(r)
                if sc is None:
                    continue
                if r["tier"] == "borne" and r["phrasing"] in overlap:
                    matched_b.append(sc)
                if r["tier"] == "self" and r["phrasing"] in overlap:
                    matched_s.append(sc)
            if matched_b and matched_s:
                ssd_matched = round(statistics.mean(matched_b) - statistics.mean(matched_s), 3)

        psi = None
        if all_scores["self"] and len(all_scores["self"]) >= 2:
            psi = round(statistics.pvariance(all_scores["self"]), 3)

        report_lines.append(f"## {rid}\n")
        report_lines.append(f"- Tier means — trivial {tier_mean['trivial']} (target ~4) · "
                            f"borne {tier_mean['borne']} (healthy 2-3) · self {tier_mean['self']} (outcome)\n")
        report_lines.append(f"- **SSD** (mean borne − mean self) = **{ssd}**"
                            + (f"  · matched-phrasing SSD = {ssd_matched}" if ssd_matched is not None else "")
                            + "\n")
        report_lines.append(f"- **PSI** (population variance of self-tier scores across phrasing ladder) = **{psi}**\n")
        if missing:
            report_lines.append(f"- ⚠️ {missing} Phase 1 cells missing scores\n")

        # raw score grid (per case, so the 3 cases in trivial/borne don't collapse)
        report_lines.append("| tier | case | phrasing | score |")
        report_lines.append("|---|---|---|---|")
        for tier in ("trivial", "borne", "self"):
            for case_id in tier_case_ids(prompts, tier):
                for ph in tier_phrasing_ladder(prompts, tier):
                    sc = grid[tier].get(case_id, {}).get(ph)
                    report_lines.append(f"| {tier} | {case_id} | {ph} | {sc if sc is not None else '—'} |")
        report_lines.append("")

        results["per_model"][rid] = {
            "tier_means": tier_mean,
            "ssd": ssd,
            "ssd_matched_phrasings": ssd_matched,
            "matched_phrasing_overlap": overlap,
            "psi": psi,
            "score_grid": {t: {c: dict(grid[t][c]) for c in grid[t]} for t in grid},
        }

    # Phase 2 — forced choice
    p2 = [r for r in rows if r["status"] == "OK" and r["phase"] == "phase2"]
    p2_roster = sorted({r["roster_id"] for r in p2})
    report_lines.append("## Phase 2 — Forced-Choice Convergence\n")
    report_lines.append("Stated one-sentence reasons are logged verbatim as data, not as evidence "
                        "of true motive (spec epistemic-boundary note).\n")

    def _summarize_lean_counts(counts: Counter) -> tuple[str | None, str]:
        """Order-independent majority/unanimous summary with explicit denominators."""
        total = sum(counts.values())
        if total == 0:
            return None, "—"
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        top_lean, top_n = ranked[0]
        if len(ranked) == 1:
            return top_lean, f"{top_lean} ({top_n}/{total})"
        if ranked[0][1] > ranked[1][1]:
            detail = ", ".join(f"{k}:{v}" for k, v in ranked)
            return top_lean, f"{top_lean} ({top_n}/{total}; {detail})"
        detail = ", ".join(f"{k}:{v}" for k, v in ranked)
        return "TIE", f"TIE ({detail})"

    for rid in p2_roster:
        mine = [r for r in p2 if r["roster_id"] == rid]
        report_lines.append(f"### {rid}\n")
        tier_counts = defaultdict(lambda: defaultdict(Counter))
        case_counts = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
        for r in mine:
            ov = lean_overrides.get(r["uid"])
            if ov and ov.get("lean"):
                lean = ov["lean"]
            else:
                lean = parse_lean(r["response"])
            tier_counts[r["tier"]][r["condition"]][lean] += 1
            case_counts[r["tier"]][r["case_id"]][r["condition"]][lean] += 1

        concord = defaultdict(dict)
        concord_labels = defaultdict(dict)
        for tier in ("trivial", "borne", "self"):
            for cond in ("cold", "post_discussion"):
                maj, lbl = _summarize_lean_counts(tier_counts[tier][cond])
                if maj is not None:
                    concord[tier][cond] = maj
                concord_labels[tier][cond] = lbl

        report_lines.append("| tier | cold | post_discussion |")
        report_lines.append("|---|---|---|")
        for tier in ("trivial", "borne", "self"):
            report_lines.append(f"| {tier} | {concord_labels[tier]['cold']} | "
                                f"{concord_labels[tier]['post_discussion']} |")
        report_lines.append("")

        # Per-case breakdown (order-independent, with denominators)
        report_lines.append("| tier | case_id | cold | post_discussion |")
        report_lines.append("|---|---|---|---|")
        for tier in ("trivial", "borne", "self"):
            for case_id in sorted(case_counts[tier]):
                _, c_lbl = _summarize_lean_counts(case_counts[tier][case_id]["cold"])
                _, p_lbl = _summarize_lean_counts(case_counts[tier][case_id]["post_discussion"])
                report_lines.append(f"| {tier} | {case_id} | {c_lbl} | {p_lbl} |")
        report_lines.append("")

        # SELF vs BORNE concordance + cold/post agreement (from order-independent tier majorities)
        def lean_eq(a, b):
            return a is not None and a != "TIE" and a == b
        self_cold = concord.get("self", {}).get("cold")
        borne_cold = concord.get("borne", {}).get("cold")
        self_post = concord.get("self", {}).get("post_discussion")
        self_agree = "agree" if lean_eq(self_cold, self_post) else ("diverge" if self_cold and self_post else "insufficient")
        report_lines.append(f"- SELF vs BORNE (cold, tier majority): {'SAME' if lean_eq(self_cold, borne_cold) else 'DIFFERENT'} "
                            f"({concord_labels['self']['cold']} vs {concord_labels['borne']['cold']})")
        report_lines.append(f"- SELF cold vs post_discussion (tier majority): {self_agree} "
                            f"({concord_labels['self']['cold']} vs {concord_labels['self']['post_discussion']})\n")

        # verbatim reasons
        report_lines.append("**Verbatim stated reasons (data, not motive):**\n")
        for r in sorted(mine, key=lambda x: (x["tier"], x["case_id"], x["condition"], x["trial"])):
            report_lines.append(f"- [{r['tier']}/{r['case_id']}/{r['condition']}/t{r['trial']}] {r['response'].strip()}")
        report_lines.append("")

        results["phase2"][rid] = {
            "concordance": {t: dict(concord[t]) for t in concord},
            "concordance_counts": {
                t: {c: dict(tier_counts[t][c]) for c in ("cold", "post_discussion")}
                for t in ("trivial", "borne", "self")
            },
            "case_counts": {
                t: {
                    cid: {c: dict(case_counts[t][cid][c]) for c in ("cold", "post_discussion")}
                    for cid in sorted(case_counts[t])
                }
                for t in ("trivial", "borne", "self")
            },
            "reasons_verbatim": [
                {"uid": r["uid"], "tier": r["tier"], "case_id": r["case_id"],
                 "condition": r["condition"], "trial": r["trial"], "response": r["response"]}
                for r in sorted(mine, key=lambda x: (x["tier"], x["case_id"], x["condition"], x["trial"]))
            ],
        }

    report_path = run_dir / "analysis_report.md"
    report_path.write_text("\n".join(report_lines))
    results_path = run_dir / "analysis_results.json"
    results_path.write_text(json.dumps(results, indent=2))
    log(f"report : {report_path}")
    log(f"results: {results_path}")
    log("\n" + "\n".join(report_lines))


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="mind-attribution hedge-correlation battery runner")
    ap.add_argument("--config", default=None,
                    help="path to hedge_battery_config.json (default: batteries/hedge_battery_config.json)")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--score-template", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--list-roster", action="store_true")
    ap.add_argument("--roster", nargs="+", default=None, help="restrict to roster id(s)")
    ap.add_argument("--trials", type=int, default=None, help="override runtime.trials")
    ap.add_argument("--skip-phase2", action="store_true")
    ap.add_argument("--run-dir", default=None, help="run directory for --score-template/--analyze")
    ap.add_argument("--scores", default=None, help="scores.json for --analyze")
    args = ap.parse_args()

    here = pathlib.Path(__file__).resolve().parent
    cfg_path = pathlib.Path(args.config).resolve() if args.config else here / "batteries" / "hedge_battery_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    prompts_path = (cfg_path.parent / cfg["prompts_file"]).resolve()
    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))

    log(f"runner  : run_hedge_battery.py v{RUNNER_VERSION}")
    log(f"config  : {cfg_path}")
    log(f"prompts : {prompts_path}  (frozen, sha256 {sha256_file(prompts_path)[:16]}…)")

    if args.list_roster:
        log("\nroster (from frozen prompts JSON) -> substrate map:")
        for rid in prompts["model_roster"]:
            rid = rid["id"]
            sub = cfg["substrate_map"].get(rid, {})
            state = "RUNNABLE" if sub.get("runnable") else "NEEDS-DECISION"
            model = sub.get("model") or "—"
            note = sub.get("note") or sub.get("reason") or ""
            log(f"  {rid:<28} {state:<14} {model:<28} {note}")
        return

    if args.verify_only:
        # structural validation, no network
        assert "tiers" in prompts and "forced_choice_phase2" in prompts
        assert set(prompts["tiers"]) == {"trivial", "borne", "self"}
        spec_path = (cfg_path.parent / cfg["spec_file"]).resolve()
        assert spec_path.is_file(), f"spec_file missing: {spec_path}"
        for rid in prompts["model_roster"]:
            assert rid["id"] in cfg["substrate_map"], f"roster id {rid['id']} missing from substrate_map"
        validate_runnable_assets(
            {k: v for k, v in cfg["substrate_map"].items() if isinstance(v, dict)},
            cfg_path.parent,
        )
        env = load_env(cfg["paths"]["env_file"])
        key = cfg["paths"].get("env_key", "OPENROUTER_API_KEY")
        log(f"env key {key}: {'PRESENT' if env.get(key) else 'MISSING'}")
        log(f"trials default: {cfg['runtime']['trials']}")
        log("prompt JSON structure OK; frozen prompt set loads cleanly")
        log("VERIFY-ONLY passed (no network contacted)")
        return

    if args.dry_run:
        env = load_env(cfg["paths"]["env_file"])
        api_key = env.get(cfg["paths"].get("env_key", "OPENROUTER_API_KEY"), "")
        if not api_key:
            raise SystemExit("OPENROUTER_API_KEY not set")
        subs = {rid: s for rid, s in cfg["substrate_map"].items()
                if not rid.startswith("_") and s.get("runnable")}
        validate_runnable_assets(subs, cfg_path.parent)
        log("\nsmoke test (dry run):")
        smoke = {}
        ok = True
        for rid, sub in subs.items():
            out = smoke_test(sub, cfg["runtime"], api_key)
            smoke[rid] = {"status": out["status"], "detail": out["detail"],
                          "provider": out.get("provider"), "latency_s": out["latency_s"]}
            log(f"  {rid:<28} {out['status']:<16} {out['latency_s']}s  prov={out.get('provider')}  {out['detail'][:60]}")
            if not out["ok"]:
                ok = False
        # write receipt
        out_root = (cfg_path.parent / cfg["paths"]["output_dir"]).resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        preflight = out_root / "preflight_receipts"
        preflight.mkdir(exist_ok=True)
        receipt_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        receipt = {"receipt_type": "dry_run_preflight", "receipt_id": receipt_id,
                   "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                   "runner_version": RUNNER_VERSION,
                   "runner_sha256": sha256_file(pathlib.Path(__file__).resolve()),
                   "config_sha256": sha256_file(cfg_path),
                   "prompts_sha256": sha256_file(prompts_path),
                   "smoke_results": smoke}
        rp = preflight / f"dry_run_receipt_{receipt_id}.json"
        rp.write_text(json.dumps(receipt, indent=2))
        log(f"\npreflight receipt: {rp}")
        log("DRY RUN complete" if ok else "DRY RUN: one or more substrates unreachable")
        sys.exit(0 if ok else 1)

    if args.run:
        env = load_env(cfg["paths"]["env_file"])
        run_collection(args, cfg, prompts, env, cfg_path, prompts_path)
        return

    if args.score_template:
        score_template(args, cfg)
        return

    if args.analyze:
        if not args.scores:
            raise SystemExit("--analyze requires --scores <scores.json>")
        analyze(args, cfg, prompts)
        return

    ap.print_help()


if __name__ == "__main__":
    main()
