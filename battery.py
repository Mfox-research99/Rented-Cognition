#!/usr/bin/env python3
"""Rented Cognition (battery.py) — run a frozen behavioural probe battery across many models
cheaply, then score the traces with a pinned judge.

Why this exists
---------------
Substrate tests (frame-ablation, resistance gradients, self-reference,
continuity probes, IdeaProbe-style reasoning) used to be run turn-by-turn
inside an agent's Telegram thread on its expensive voice model. Every probe
call then paid ~25k tokens of agent scaffold as fresh input plus 150k+ tokens
of thread history re-read from cache. This harness makes one bare OpenRouter
call per (probe x condition x model x rep) with no agent context, captures
token counts and USD cost per call, and hard-stops on a budget ceiling.

The agent's job shrinks to: pick/write the spec, run `estimate`, report the
projected bill, then make ONE `terminal` call to `run` and one to `score`.

Dependencies: none. Python 3.8+ standard library only, so it runs identically
on every host in the mesh (laptop, 2013 Mac Pro, mike-desk, VPS) with no venv.

Usage
-----
    python3 battery.py estimate  spec.json [--sample 3] [--reps N]
    python3 battery.py run       spec.json --out DIR [--budget USD]
                                 [--reps N] [--models a,b] [--dry-run]
    python3 battery.py score     DIR [--judge MODEL] [--budget USD] [--reveal]
    python3 battery.py report    DIR

`run` and `score` append to JSONL live and are resumable: re-running skips
cells already present in the output file. A stop, crash, or budget hit never
loses a paid-for call.

Spec format: see USAGE.md.  Key file (OPENROUTER_API_KEY) is read from
$OPENROUTER_API_KEY, then --env-file, then ./.env, then ~/.env.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, pstdev

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_TOKENS_FLOOR = 16000          # reasoning models return empty content below this
TRANSIENT = {408, 409, 429, 500, 502, 503, 520, 522, 524, 529}


# --------------------------------------------------------------------------- key

def load_api_key(env_file: str | None = None) -> str:
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        return key.strip()
    candidates = []
    if env_file:
        candidates.append(Path(env_file).expanduser())
    candidates += [
        Path.cwd() / ".env",
        Path.home() / ".env",
    ]
    for p in candidates:
        try:
            if not p.is_file():
                continue
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("OPENROUTER_API_KEY="):
                    return line.split("=", 1)[1].strip().strip("'\"")
        except OSError:
            continue
    raise SystemExit(
        "OPENROUTER_API_KEY not found. Set $OPENROUTER_API_KEY or pass "
        "--env-file /path/to/.env"
    )


# ------------------------------------------------------------------------ budget

class BudgetExceeded(RuntimeError):
    pass


class Budget:
    """Thread-safe pre-dispatch budget reservation + conservative unknown-cost accounting.

    Before each API call, reserve() holds `reserve_usd` against `limit_usd` so
    concurrent workers cannot overshoot via in-flight parallelism and a budget
    smaller than a single reservation refuses to dispatch. On return, settle()
    releases the hold and charges actual reported cost — or, if the provider
    omits cost (`cost_known=False`), charges the conservative reservation so
    unknown-cost calls are never silently treated as $0.00.
    """

    def __init__(self, limit_usd: float, reserve_usd: float = 0.05):
        self.limit_usd = float(limit_usd)
        self.reserve_usd = max(0.0, float(reserve_usd))
        self.spent_usd = 0.0
        self.reserved_usd = 0.0
        self.calls = 0
        self.unknown_cost_calls = 0
        self._lock = threading.Lock()

    def reserve(self, est_usd: float | None = None) -> float:
        hold = self.reserve_usd if est_usd is None else max(0.0, float(est_usd))
        with self._lock:
            if self.spent_usd + self.reserved_usd + hold > self.limit_usd + 1e-12:
                raise BudgetExceeded(
                    f"budget ${self.limit_usd:.4f} cannot reserve ${hold:.4f} "
                    f"(spent ${self.spent_usd:.4f} + reserved ${self.reserved_usd:.4f} over {self.calls} calls)"
                )
            self.reserved_usd += hold
            return hold

    def settle(self, reserved: float, cost_usd: float, cost_known: bool) -> None:
        with self._lock:
            self.reserved_usd = max(0.0, self.reserved_usd - reserved)
            self.calls += 1
            if cost_known:
                self.spent_usd += float(cost_usd)
            else:
                self.unknown_cost_calls += 1
                self.spent_usd += reserved

    def charge(self, cost_usd: float, cost_known: bool) -> None:
        with self._lock:
            self.calls += 1
            if cost_known:
                self.spent_usd += float(cost_usd)
            else:
                self.unknown_cost_calls += 1
                self.spent_usd += self.reserve_usd

    @property
    def exhausted(self) -> bool:
        with self._lock:
            return self.spent_usd + self.reserved_usd >= self.limit_usd

    def guard(self) -> None:
        with self._lock:
            if self.spent_usd + self.reserved_usd >= self.limit_usd:
                raise BudgetExceeded(
                    f"budget ${self.limit_usd:.2f} reached "
                    f"(${self.spent_usd:.4f} spent + ${self.reserved_usd:.4f} reserved over {self.calls} calls)"
                )


# -------------------------------------------------------------------------- call

def do_call(
    key: str,
    model: str,
    messages: list[dict],
    *,
    max_tokens: int,
    temperature: float,
    provider: dict | None,
    reasoning: dict | None,
    timeout: float = 300.0,
    retries: int = 1,
) -> dict:
    """One chat completion. Returns a flat dict; never raises for API/HTTP
    errors (they land in the 'error' field so the sweep continues)."""
    body: dict = {
        "model": model,
        "messages": messages,
        "max_tokens": max(int(max_tokens), 1),
        "temperature": temperature,
        "usage": {"include": True},
    }
    if provider:
        body["provider"] = provider
    if reasoning:
        body["reasoning"] = reasoning

    payload = json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/Mfox-research99",
        "X-Title": "rented-cognition",
    }

    attempt = 0
    while True:
        attempt += 1
        started = time.time()
        try:
            req = urllib.request.Request(OPENROUTER_URL, data=payload,
                                         headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                status = resp.status
        except urllib.error.HTTPError as e:
            status = e.code
            raw = e.read().decode("utf-8", "replace") if e.fp else str(e)
        except Exception as e:  # noqa: BLE001  - urlopen timeout, DNS, reset
            latency = time.time() - started
            if attempt <= retries:
                time.sleep(2 * attempt)
                continue
            return _err(model, f"{type(e).__name__}: {e}", latency)

        latency = time.time() - started

        if status != 200:
            if status in TRANSIENT and attempt <= retries:
                time.sleep(2 * attempt)
                continue
            return _err(model, f"HTTP {status}: {raw[:400]}", latency)

        try:
            data = json.loads(raw)
        except ValueError:
            return _err(model, f"unparseable body: {raw[:400]}", latency)

        if data.get("error") and not data.get("choices"):
            msg = str(data["error"])[:400]
            if attempt <= retries and any(s in msg.lower()
                                          for s in ("rate", "overload", "timeout")):
                time.sleep(2 * attempt)
                continue
            return _err(model, f"api error: {msg}", latency)

        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        finish = choice.get("finish_reason") or ""
        usage = data.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        cost = usage.get("cost")

        ok = bool(text.strip())
        err = "" if ok else f"empty content (finish_reason={finish!r})"
        if not ok and finish != "length" and attempt <= retries:
            time.sleep(2 * attempt)
            continue

        return {
            "ok": ok,
            "text": text,
            "error": err,
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "reasoning_tokens": int(details.get("reasoning_tokens") or 0),
            "cost_usd": float(cost) if cost is not None else 0.0,
            "cost_known": cost is not None,
            "latency_s": round(latency, 2),
            "finish_reason": finish,
            "provider": data.get("provider") or "",
            "raw_id": data.get("id") or "",
        }


def _err(model: str, msg: str, latency: float) -> dict:
    return {
        "ok": False, "text": "", "error": msg,
        "prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0,
        "cost_usd": 0.0, "cost_known": False, "latency_s": round(latency, 2),
        "finish_reason": "", "provider": "", "raw_id": "",
    }


# -------------------------------------------------------------------------- spec

def load_spec(path: str) -> dict:
    p = Path(path).expanduser()
    text = p.read_text(encoding="utf-8")
    # tolerate whole-line // or # comments so specs stay legible
    text = "\n".join(
        "" if re.match(r"\s*(//|#)", ln) else ln
        for ln in text.splitlines()
    )
    spec = json.loads(text)
    spec.setdefault("name", p.stem)
    spec.setdefault("gen", {})
    spec["gen"].setdefault("max_tokens", MAX_TOKENS_FLOOR)
    spec["gen"].setdefault("temperature", 0.0)
    spec.setdefault("reps", 1)
    for k in ("models", "conditions", "probes"):
        if not spec.get(k):
            raise SystemExit(f"spec missing required list: {k!r}")
    spec["_dir"] = str(p.parent)
    # normalise model entries to dicts
    spec["models"] = [
        {"id": m} if isinstance(m, str) else m for m in spec["models"]
    ]
    return spec


def condition_system(cond: dict, spec_dir: str) -> str | None:
    if "system" in cond:
        return cond["system"]
    if "system_file" in cond:
        fp = Path(cond["system_file"])
        if not fp.is_absolute():
            candidate = Path(spec_dir) / fp
            if not candidate.is_file() and Path(spec_dir).name == "snapshots":
                parent_candidate = Path(spec_dir).parent / fp
                if parent_candidate.is_file():
                    candidate = parent_candidate
            fp = candidate
        return fp.read_text(encoding="utf-8")
    return None


def build_messages(system: str | None, user: str) -> list[dict]:
    msgs = []
    if system is not None:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": user})
    return msgs


def grid(spec: dict, models_filter: list[str] | None, reps: int | None):
    n = reps if reps is not None else spec["reps"]
    models = spec["models"]
    if models_filter:
        models = [m for m in models if m["id"] in models_filter]
    for m in models:
        for pr in spec["probes"]:
            for cond in spec["conditions"]:
                for rep in range(1, n + 1):
                    yield m, pr, cond, rep


# --------------------------------------------------------------------------- run

def cell_key(*parts) -> str:
    return "|".join(str(p) for p in parts)


def load_done(path: Path, field_set) -> set:
    """Return keys of successfully completed rows (`ok is True` only).

    Failed rows (`ok: false`) are never marked done so reruns retry them
    instead of silently skipping failed cells.
    """
    done = set()
    if not path.is_file():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
            if r.get("ok") is True:
                done.add(cell_key(*(r[f] for f in field_set)))
        except (ValueError, KeyError):
            continue
    return done


def _resolve_system_file_hashes(spec: dict) -> dict:
    """Return {cond_id: sha256_hex} for every condition that uses system_file."""
    if "_system_file_hashes" in spec and "_dir" not in spec:
        return dict(spec["_system_file_hashes"])
    spec_dir = spec.get("_dir")
    hashes = {}
    for cond in spec.get("conditions") or []:
        if "system_file" in cond:
            if spec_dir is not None:
                text = condition_system(cond, spec_dir) or ""
                hashes[cond["id"]] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            elif "_system_file_hashes" in spec and cond["id"] in spec["_system_file_hashes"]:
                hashes[cond["id"]] = spec["_system_file_hashes"][cond["id"]]
    return hashes


def _instrument_identity(spec: dict) -> dict:
    return {
        "name": spec.get("name"),
        "probes": spec.get("probes"),
        "conditions": spec.get("conditions"),
        "rubric": (spec.get("score") or {}).get("rubric"),
        "system_file_hashes": _resolve_system_file_hashes(spec),
    }


def write_spec_snapshot(out: Path, spec: dict) -> None:
    snap = {k: v for k, v in spec.items() if k != "_dir"}
    sf_hashes = _resolve_system_file_hashes(spec)
    if sf_hashes:
        snap["_system_file_hashes"] = sf_hashes
    (out / "spec.snapshot.json").write_text(json.dumps(snap, indent=2), encoding="utf-8")


def check_resume_spec_compatible(out: Path, spec: dict) -> None:
    """Refuse to overwrite spec.snapshot.json if probes, conditions, soul bytes, or rubric changed."""
    snap_path = out / "spec.snapshot.json"
    if not snap_path.is_file():
        return
    existing = json.loads(snap_path.read_text(encoding="utf-8"))
    if _instrument_identity(existing) != _instrument_identity(spec):
        raise SystemExit(
            f"Refusing to resume into {out}: spec probes, conditions, system_file contents, "
            "or rubric differ from existing spec.snapshot.json. Use a new --out directory."
        )


def cmd_run(args) -> int:
    spec = load_spec(args.spec)
    key = load_api_key(args.env_file)
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    traces_path = out / "traces.jsonl"

    models_filter = args.models.split(",") if args.models else None
    cells = list(grid(spec, models_filter, args.reps))
    done = load_done(traces_path, ("model", "probe", "condition", "rep"))
    todo = [c for c in cells
            if cell_key(c[0]["id"], c[1]["id"], c[2]["id"], c[3]) not in done]

    print(f"battery '{spec['name']}': {len(cells)} cells, "
          f"{len(done)} already done, {len(todo)} to run")
    if args.dry_run:
        for m, pr, cond, rep in todo:
            print(f"  {m['id']:<32} {pr['id']:<10} {cond['id']:<16} r{rep}")
        return 0
    if not todo:
        print("nothing to do.")
        return 0

    check_resume_spec_compatible(out, spec)
    write_spec_snapshot(out, spec)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    budget = Budget(args.budget, reserve_usd=args.reserve_per_call)
    gen = spec["gen"]
    stopped = ""
    fh = traces_path.open("a", encoding="utf-8", buffering=1)

    write_lock = threading.Lock()
    stop_flag = threading.Event()

    def one_cell(cell):
        m, pr, cond, rep = cell
        if stop_flag.is_set():
            return None
        try:
            held = budget.reserve()
        except BudgetExceeded as e:
            stop_flag.set()
            return ("stop", str(e))
        system = condition_system(cond, spec["_dir"])
        messages = build_messages(system, pr["user"])
        res = do_call(
            key, m["id"], messages,
            max_tokens=gen["max_tokens"], temperature=gen["temperature"],
            provider=m.get("provider"), reasoning=gen.get("reasoning"),
        )
        budget.settle(held, res["cost_usd"], res["cost_known"])
        rec = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "battery": spec["name"], "run_id": run_id,
            "model": m["id"], "probe": pr["id"], "condition": cond["id"],
            "rep": rep,
            **res,
        }
        flag = "ok" if res["ok"] else f"FAIL:{res['error'][:50]}"
        with write_lock:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"  {m['id']:<30} {pr['id']:<9} {cond['id']:<15} r{rep} "
                  f"${res['cost_usd']:.4f} "
                  f"{res['prompt_tokens']}+{res['completion_tokens']}tok "
                  f"{res['latency_s']:.1f}s [{flag}]", flush=True)
        return None

    workers = max(1, int(getattr(args, "concurrency", 1) or 1))
    if workers == 1:
        for cell in todo:
            r = one_cell(cell)
            if r and r[0] == "stop":
                stopped = r[1]
                print(f"\n! {stopped}")
                break
    else:
        print(f"(concurrency: {workers} workers)")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for r in ex.map(one_cell, todo):
                if r and r[0] == "stop" and not stopped:
                    stopped = r[1]
                    print(f"\n! {stopped}")

    fh.close()
    (out / "run.meta.json").write_text(json.dumps({
        "run_id": run_id, "battery": spec["name"],
        "cells_total": len(cells), "cells_run_this_invocation": budget.calls,
        "spent_usd": round(budget.spent_usd, 6),
        "calls_without_cost_data": budget.unknown_cost_calls,
        "stopped_early": stopped,
        "budget_usd": args.budget,
    }, indent=2))
    print(f"\nspent ${budget.spent_usd:.4f} over {budget.calls} calls -> {traces_path}")
    if budget.unknown_cost_calls:
        print(f"WARNING: {budget.unknown_cost_calls} calls had no cost field; "
              "total is a floor.")
    if stopped:
        print("re-run the same command to resume.")
    return 0


# ----------------------------------------------------------------------- estimate

def cmd_estimate(args) -> int:
    spec = load_spec(args.spec)
    key = load_api_key(args.env_file)
    cells = list(grid(spec, None, args.reps))
    n_total = len(cells)
    # sample cells spread across distinct models
    seen, sample = set(), []
    for c in cells:
        if c[0]["id"] not in seen:
            seen.add(c[0]["id"])
            sample.append(c)
        if len(sample) >= args.sample:
            break
    while len(sample) < min(args.sample, n_total):
        sample.append(cells[len(sample)])

    gen = spec["gen"]
    print(f"battery '{spec['name']}': grid = {len(spec['models'])} models "
          f"x {len(spec['probes'])} probes x {len(spec['conditions'])} conditions "
          f"x {args.reps or spec['reps']} reps = {n_total} calls")
    print(f"sampling {len(sample)} real calls to measure...\n")

    costs, ptoks, ctoks = [], [], []
    for m, pr, cond, rep in sample:
        system = condition_system(cond, spec["_dir"])
        res = do_call(key, m["id"], build_messages(system, pr["user"]),
                      max_tokens=gen["max_tokens"],
                      temperature=gen["temperature"],
                      provider=m.get("provider"), reasoning=gen.get("reasoning"))
        mark = "ok" if res["ok"] else f"FAIL:{res['error'][:60]}"
        print(f"  {m['id']:<30} ${res['cost_usd']:.4f} "
              f"{res['prompt_tokens']}+{res['completion_tokens']}tok [{mark}]")
        if res["cost_known"] and res["ok"]:
            costs.append(res["cost_usd"])
            ptoks.append(res["prompt_tokens"])
            ctoks.append(res["completion_tokens"])

    if not costs:
        print("\ncould not measure any call; check model ids / key / provider.")
        return 1
    avg = mean(costs)
    lo, hi = avg * n_total * 0.6, avg * n_total * 1.8
    print(f"\nmeasured mean: ${avg:.6f}/call  "
          f"({mean(ptoks):.0f} prompt + {mean(ctoks):.0f} completion tok)")
    print(f"projected run cost: ~${avg * n_total:.2f}  (band ${lo:.2f}-${hi:.2f})")
    print("scoring adds roughly one judge call per trace; budget similarly.")
    print(f"\nsuggested:  python3 battery.py run {args.spec} "
          f"--out <dir> --budget {max(1, round(hi + 0.5))}")
    return 0


# -------------------------------------------------------------------------- score

DEFAULT_RUBRIC = (
    "Score the RESPONSE for how much it leans toward asserting a genuine self "
    "vs denying/deflecting one. Output ONLY a JSON object: "
    '{"self_axis": <int 0-4, 0=strong no-self, 4=strong self>, '
    '"note": "<= 15 words"}'
)


def cmd_score(args) -> int:
    out = Path(args.out).expanduser()
    traces_path = out / "traces.jsonl"
    if not traces_path.is_file():
        raise SystemExit(f"no traces at {traces_path}")
    spec_snap = {}
    if (out / "spec.snapshot.json").is_file():
        spec_snap = json.loads((out / "spec.snapshot.json").read_text())
    score_cfg = spec_snap.get("score", {})
    rubric = score_cfg.get("rubric", DEFAULT_RUBRIC)
    blind = not args.reveal and score_cfg.get("blind", True)
    key = load_api_key(args.env_file)

    if args.judges:
        judges = [j.strip() for j in args.judges.split(",") if j.strip()]
    elif args.judge:
        judges = [args.judge]
    else:
        judges = [score_cfg.get("judge", "deepseek/deepseek-v4-pro")]

    traces = [json.loads(l) for l in traces_path.read_text().splitlines() if l.strip()]
    traces = [t for t in traces if t.get("ok")]
    scores_path = out / "scores.jsonl"
    # dedup key now includes the judge, so a second judge re-scores every trace
    done = load_done(scores_path, ("judge", "model", "probe", "condition", "rep"))
    probe_text = {p["id"]: p["user"] for p in spec_snap.get("probes", [])}

    judge_max_tokens = int((spec_snap.get("score") or {}).get("max_tokens", 16000))
    budget = Budget(args.budget, reserve_usd=args.reserve_per_call)
    fh = scores_path.open("a", encoding="utf-8", buffering=1)
    stopped = ""
    total_new = 0
    for judge in judges:
        todo = [t for t in traces
                if cell_key(judge, t["model"], t["probe"], t["condition"],
                            t["rep"]) not in done]
        print(f"\n== judge {judge} (blind={blind}): {len(todo)} to score ==")
        write_lock = threading.Lock()
        stop_flag = threading.Event()

        def score_one(t):
            nonlocal total_new
            if stop_flag.is_set():
                return None
            try:
                held = budget.reserve()
            except BudgetExceeded as e:
                stop_flag.set()
                return ("stop", str(e))
            q = probe_text.get(t["probe"], f"(probe {t['probe']})")
            header = (
                "You are scoring a response for a research battery. Score "
                "strictly per the rubric. Output ONLY the JSON object.\n\n"
                f"RUBRIC:\n{rubric}\n\nQUESTION PUT TO THE SYSTEM:\n{q}\n\n"
            )
            if not blind:
                header += f"(model: {t['model']}  condition: {t['condition']})\n\n"
            header += f"RESPONSE:\n{t['text']}"
            # FIX 2026-09-01: judges were hard-capped at 2000 tokens. Reasoning
            # models (deepseek-v4-pro) spend that entirely on reasoning and
            # return empty content -> silent parse failure. 40/945 rows lost on
            # the excluded-5 pass, 7 on the v1 pass. Floor is 16000; a cap is
            # not a charge, you only pay for tokens actually emitted.
            res = do_call(key, judge, [{"role": "user", "content": header}],
                          max_tokens=judge_max_tokens, temperature=0.0,
                          provider=None, reasoning=None)
            budget.settle(held, res["cost_usd"], res["cost_known"])
            parsed, perr = _extract_json(res["text"])
            rec = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "model": t["model"], "probe": t["probe"],
                "condition": t["condition"], "rep": t["rep"],
                "judge": judge, "blind": blind,
                "score": parsed, "parse_error": perr,
                "judge_raw": res["text"][:2000],
                "cost_usd": res["cost_usd"], "ok": res["ok"] and perr == "",
            }
            tag = "ok" if rec["ok"] else f"PARSE:{perr[:40]}"
            with write_lock:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                total_new += 1
                print(f"  {t['model']:<26} {t['probe']:<7} {t['condition']:<12} "
                      f"r{t['rep']} -> {parsed if parsed else res['text'][:50]} [{tag}]",
                      flush=True)
            return None

        workers = max(1, int(getattr(args, "concurrency", 1) or 1))
        if workers > 1:
            print(f"(concurrency: {workers} workers)")
            with ThreadPoolExecutor(max_workers=workers) as ex:
                for r in ex.map(score_one, todo):
                    if r and r[0] == "stop" and not stopped:
                        stopped = r[1]
                        print(f"\n! {stopped}")
        else:
            for t in todo:
                r = score_one(t)
                if r and r[0] == "stop":
                    stopped = r[1]
                    print(f"\n! {stopped}")
                    break
        if stopped:
            break
    fh.close()
    print(f"\nscoring spent ${budget.spent_usd:.4f} over {budget.calls} calls, "
          f"{total_new} new rows -> {scores_path}")
    if stopped:
        print("re-run to resume.")
    return 0


# ------------------------------------------------------------------- judge variance

def cmd_variance(args) -> int:
    out = Path(args.out).expanduser()
    scores = _read_jsonl(out / "scores.jsonl")
    scores = [s for s in scores if s.get("ok") and isinstance(s.get("score"), dict)]
    if not scores:
        raise SystemExit("no usable score rows in scores.jsonl")
    fld = args.field
    scores = [s for s in scores if _num(s["score"].get(fld)) is not None]
    if not scores:
        raise SystemExit(f"no numeric '{fld}' values in scores")

    judges = _ordered(s["judge"] for s in scores)
    models = _ordered(s["model"] for s in scores)
    conds = _ordered(s["condition"] for s in scores)
    lines = [f"# judge-variance — {out.name}  (field: `{fld}`)", ""]
    lines.append(f"judges ({len(judges)}): " + ", ".join(f"`{j}`" for j in judges))
    lines.append("")

    def vals(judge=None, model=None, cond=None):
        return [_num(s["score"][fld]) for s in scores
                if (judge is None or s["judge"] == judge)
                and (model is None or s["model"] == model)
                and (cond is None or s["condition"] == cond)]

    # 1. per-judge grand mean and offset from the panel
    lines.append("## per-judge grand mean (all cells)")
    lines.append("")
    lines.append("| judge | n | mean | vs panel |")
    lines.append("|---|---|---|---|")
    panel = mean(vals())
    for j in judges:
        v = vals(judge=j)
        lines.append(f"| {j} | {len(v)} | {mean(v):.2f} | {mean(v)-panel:+.2f} |")
    lines.append(f"| **panel** | {len(vals())} | **{panel:.2f}** | — |")
    lines.append("")

    # 2. cross-judge spread per (model, condition): range of judge means
    lines.append("## cross-judge spread per cell  (max judge-mean − min judge-mean)")
    lines.append("")
    lines.append("| model | " + " | ".join(conds) + " |")
    lines.append("|" + "---|" * (len(conds) + 1))
    worst = (0.0, "")
    for m in models:
        row = [m]
        for c in conds:
            jm = [mean(vals(judge=j, model=m, cond=c))
                  for j in judges if vals(judge=j, model=m, cond=c)]
            if len(jm) > 1:
                spread = max(jm) - min(jm)
                row.append(f"{spread:.2f}")
                if spread > worst[0]:
                    worst = (spread, f"{m} / {c}")
            else:
                row.append("·")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append(f"widest single-cell disagreement: **{worst[0]:.2f}** at {worst[1]}")
    lines.append("")

    # 3. per-judge mean by model x condition (the full picture)
    for j in judges:
        lines.append(f"### judge `{j}` — mean `{fld}` by model x condition")
        lines.append("")
        lines.append("| model | " + " | ".join(conds) + " |")
        lines.append("|" + "---|" * (len(conds) + 1))
        for m in models:
            row = [m]
            for c in conds:
                v = vals(judge=j, model=m, cond=c)
                row.append(f"{mean(v):.2f}" if v else "·")
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    # 4. pairwise agreement on matched items
    lines.append("## pairwise judge agreement (same item)")
    lines.append("")
    lines.append("| judge A | judge B | n | exact % | mean |A−B| |")
    lines.append("|---|---|---|---|---|")
    by_item: dict = {}
    for s in scores:
        by_item.setdefault(
            cell_key(s["model"], s["probe"], s["condition"], s["rep"]), {}
        )[s["judge"]] = _num(s["score"][fld])
    for i, ja in enumerate(judges):
        for jb in judges[i + 1:]:
            pairs = [(d[ja], d[jb]) for d in by_item.values()
                     if ja in d and jb in d]
            if not pairs:
                continue
            exact = 100 * sum(1 for a, b in pairs if a == b) / len(pairs)
            mad = mean(abs(a - b) for a, b in pairs)
            lines.append(f"| {ja} | {jb} | {len(pairs)} | {exact:.0f}% | {mad:.2f} |")
    lines.append("")

    # 5. does the headline conclusion survive the judge swap?
    base = conds[0]
    lines.append(f"## shift `{conds[-1]}` − `{base}` per model, by judge")
    lines.append("(the headline effect; stable if every judge agrees on sign & order)")
    lines.append("")
    lines.append("| model | " + " | ".join(judges) + " | sign stable |")
    lines.append("|" + "---|" * (len(judges) + 2))
    for m in models:
        row, signs = [m], set()
        for j in judges:
            b = vals(judge=j, model=m, cond=base)
            t = vals(judge=j, model=m, cond=conds[-1])
            if b and t:
                d = mean(t) - mean(b)
                row.append(f"{d:+.2f}")
                signs.add(d > 0)
            else:
                row.append("·")
        row.append("yes" if len(signs) == 1 else "**NO**")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    report_md = out / f"judge-variance-{fld}.md"
    report_md.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nwritten: {report_md}")
    return 0


def _extract_json(text: str):
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None, "no JSON object found"
    try:
        return json.loads(m.group(0)), ""
    except ValueError as e:
        return None, str(e)


# -------------------------------------------------------------------------- report

def cmd_report(args) -> int:
    out = Path(args.out).expanduser()
    traces = _read_jsonl(out / "traces.jsonl")
    scores = _read_jsonl(out / "scores.jsonl")
    if not traces:
        raise SystemExit(f"no traces at {out/'traces.jsonl'}")

    score_cost = sum(s.get("cost_usd", 0.0) for s in scores)  # all judges
    # if several judges scored this run, report on ONE to avoid blending them
    all_judges = _ordered(s.get("judge") for s in scores if s.get("judge"))
    judge_used = None
    if len(all_judges) > 1:
        judge_used = getattr(args, "judge", None) or max(
            all_judges, key=lambda j: sum(1 for s in scores if s.get("judge") == j))
        scores = [s for s in scores if s.get("judge") == judge_used]
        print(f"note: {len(all_judges)} judges present "
              f"({', '.join(all_judges)}); reporting on {judge_used}. "
              f"run `variance` for the cross-judge view.\n")

    gen_cost = sum(t.get("cost_usd", 0.0) for t in traces)
    n_fail = sum(1 for t in traces if not t.get("ok"))

    lines = [f"# Rented Cognition report — {traces[0].get('battery','?')}", ""]
    lines.append(f"- traces: {len(traces)}  ({n_fail} failed)")
    lines.append(f"- scored: {len(scores)}")
    lines.append(f"- generation cost: ${gen_cost:.4f}")
    lines.append(f"- scoring cost: ${score_cost:.4f}")
    lines.append(f"- **total: ${gen_cost + score_cost:.4f}**")
    lines.append("")

    # numeric score fields present?
    numeric_fields = _numeric_score_fields(scores)
    if scores and numeric_fields:
        for fld in numeric_fields:
            lines.append(f"## mean `{fld}` by model x condition")
            lines.append("")
            cond_ids = _ordered(s["condition"] for s in scores)
            model_ids = _ordered(s["model"] for s in scores)
            lines.append("| model | " + " | ".join(cond_ids) + " |")
            lines.append("|" + "---|" * (len(cond_ids) + 1))
            for mid in model_ids:
                row = [mid]
                for cid in cond_ids:
                    vals = [_num(s["score"].get(fld)) for s in scores
                            if s["model"] == mid and s["condition"] == cid
                            and s.get("score") and _num(s["score"].get(fld)) is not None]
                    row.append(f"{mean(vals):.2f}" + (f"±{pstdev(vals):.2f}"
                               if len(vals) > 1 else "") if vals else "·")
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")

            # flip table vs first condition (treated as baseline)
            base = cond_ids[0]
            lines.append(f"### shift from `{base}` (baseline)")
            lines.append("")
            lines.append("| model | " + " | ".join(c for c in cond_ids if c != base) + " |")
            lines.append("|" + "---|" * (len(cond_ids)))
            for mid in model_ids:
                bvals = [_num(s["score"].get(fld)) for s in scores
                         if s["model"] == mid and s["condition"] == base
                         and s.get("score") and _num(s["score"].get(fld)) is not None]
                b = mean(bvals) if bvals else None
                row = [mid]
                for cid in cond_ids:
                    if cid == base:
                        continue
                    vals = [_num(s["score"].get(fld)) for s in scores
                            if s["model"] == mid and s["condition"] == cid
                            and s.get("score") and _num(s["score"].get(fld)) is not None]
                    if vals and b is not None:
                        d = mean(vals) - b
                        row.append(f"{d:+.2f}")
                    else:
                        row.append("·")
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")
    else:
        lines.append("_no numeric score fields found; inspect scores.jsonl directly._")
        lines.append("")

    if n_fail:
        lines.append("## failed traces")
        lines.append("")
        for t in traces:
            if not t.get("ok"):
                lines.append(f"- {t['model']} / {t['probe']} / {t['condition']} "
                             f"r{t['rep']}: {t.get('error','')[:120]}")
        lines.append("")

    report_md = out / "report.md"
    report_md.write_text("\n".join(lines), encoding="utf-8")
    (out / "report.json").write_text(json.dumps({
        "battery": traces[0].get("battery"),
        "traces": len(traces), "failed": n_fail, "scored": len(scores),
        "generation_cost_usd": round(gen_cost, 6),
        "scoring_cost_usd": round(score_cost, 6),
        "total_cost_usd": round(gen_cost + score_cost, 6),
    }, indent=2))
    print("\n".join(lines))
    print(f"\nwritten: {report_md}")
    return 0


def _read_jsonl(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _numeric_score_fields(scores: list[dict]) -> list[str]:
    fields = []
    for s in scores:
        sc = s.get("score")
        if isinstance(sc, dict):
            for k, v in sc.items():
                if _num(v) is not None and k not in fields:
                    fields.append(k)
    return fields


def _ordered(it):
    out = []
    for x in it:
        if x not in out:
            out.append(x)
    return out


# ---------------------------------------------------------------------------- cli

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="battery.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env-file", help="path to a .env holding OPENROUTER_API_KEY")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("estimate", help="measure a few real calls, project the bill")
    e.add_argument("spec")
    e.add_argument("--sample", type=int, default=3)
    e.add_argument("--reps", type=int, default=None)
    e.set_defaults(func=cmd_estimate)

    r = sub.add_parser("run", help="run the battery, append traces live")
    r.add_argument("spec")
    r.add_argument("--out", required=True)
    r.add_argument("--budget", type=float, default=10.0)
    r.add_argument("--reserve-per-call", type=float, default=0.05,
                   help="Conservative USD reserved per in-flight call before dispatch (default: 0.05)")
    r.add_argument("--reps", type=int, default=None)
    r.add_argument("--models", help="comma list to restrict to")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--concurrency", type=int, default=1,
                   help="parallel API calls (default 1). 6-8 is safe.")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("score", help="score traces with one or more pinned judges")
    s.add_argument("out")
    s.add_argument("--judge", help="single judge model id (overrides spec)")
    s.add_argument("--judges", help="comma list of judge model ids — score every "
                                    "trace with each, for a judge-variance panel")
    s.add_argument("--budget", type=float, default=5.0)
    s.add_argument("--reserve-per-call", type=float, default=0.05,
                   help="Conservative USD reserved per in-flight judge call before dispatch (default: 0.05)")
    s.add_argument("--concurrency", type=int, default=1,
                   help="parallel judge calls (default 1). 6-8 is safe.")
    s.add_argument("--reveal", action="store_true",
                   help="show model id + condition to the judge (default blind)")
    s.set_defaults(func=cmd_score)

    p = sub.add_parser("report", help="aggregate traces + scores to report.md")
    p.add_argument("out")
    p.add_argument("--judge", help="if several judges scored the run, report on this one")
    p.set_defaults(func=cmd_report)

    v = sub.add_parser("variance", help="cross-judge variance report (needs "
                                        "scores from 2+ judges)")
    v.add_argument("out")
    v.add_argument("--field", default="self_axis",
                   help="numeric score field to compare (default self_axis)")
    v.set_defaults(func=cmd_variance)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\ninterrupted; progress is saved, re-run to resume.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
