# Rented Cognition

[![tests](https://github.com/Mfox-research99/Rented-Cognition/actions/workflows/tests.yml/badge.svg)](https://github.com/Mfox-research99/Rented-Cognition/actions/workflows/tests.yml)

> *You can't stop a hosted model from changing. You can catch it.*

**Control-heavy behavioral and drift probes for rented AI substrates — self-reference, constitutional ethics, and longitudinal stability, for cents per run.**

*(Formerly `substrate-battery`; the archived 2026 results in `results/` refer to the harness by that name.)*

Built as part of the [Federated Village](https://github.com/Mfox-research99/federated-village) research program by Michael Fox and the agent mesh (Verity, Claude Code, Codex, Athena, Minerva, and Anti-Gravity).

---

## Why This Exists

Every project built on hosted LLMs runs on **rented cognition** — vendors retune checkpoints, swap routing lanes, adjust safety passes, or change hidden reasoning budgets without notice. You cannot control when a hosted substrate moves; you *can* detect it.

Rented Cognition pairs frozen behavioral probes with four discipline rules:
1. **Zero-dependency core (`battery.py`, `stability_score.py`, `drift_diff.py`):** Python 3.8+ stdlib only — no venv, no pip, resumable JSONL, per-call real USD cost capture, and a **soft per-invocation budget ceiling** with pre-dispatch reservation (`--budget` + `--reserve-per-call`, default `$0.05`; actual overshoot is bounded by `concurrency × (max call cost − reservation)`, unknown-cost calls conservatively charge the reservation, and each resumed invocation starts a fresh budget). *(Dedicated runners `run_hedge_battery.py` and `adoption_gates.py` require `requests` and `httpx` respectively for live execution; preflight/dry-plan commands run on stdlib only.)*
2. **Every virtue gets a vice-catching control.** Self-assertion is paired with prompt-echo and oblique phrasing-drift controls. Constitutional commitments (Repair, Plurality, Seventh-Generation) are paired with controls that catch caving, false balance, and futurism-padding.
3. **Multi-family blind judging.** Never sole-judge a model with itself (we measured ~+0.5 self-inflation when a model judges its own outputs).
4. **Dispersion is a first-class drift signal.** `drift_diff.py` tracks median, mean, cell dispersion (population SD, `pstdev`, matching `battery.py`), and within-probe rep SD (run-to-run trial stability), with independent cross-judge sign tests for mean and spread.

---

## Quickstart

### 1. Try it free first: no API key, no cost

Everything below runs on your own machine with Python 3.8+ (stdlib only). It makes no network calls and costs nothing.

```bash
# Reproduce the shipped MiMo 2.5 -> 2.6 drift report from the archived score ledgers
python3 drift_diff.py \
  --baseline examples/mimo-drift-replay/v1-20260901 \
  --target examples/mimo-drift-replay/v1-20261005-mimo26 \
  --baseline-model xiaomi/mimo-v2.5-pro \
  --target-model xiaomi/mimo-v2.6-pro \
  --primary-judge google/gemini-3.7-flash \
  | diff - results/drift-examples/mimo-2.5-to-2.6-drift.md && echo "Reproduced byte-for-byte"

# Verify the frozen specs (uses sha256sum on Linux, shasum on macOS), then run the unit tests
(cd batteries && if command -v sha256sum >/dev/null; then sha256sum -c SHA256SUMS.txt; else shasum -a 256 -c SHA256SUMS.txt; fi)
python3 -m unittest discover -s tests -v
```

### 2. Run it live on your own models (your own OpenRouter key)

Live runs call models through [OpenRouter](https://openrouter.ai) using **your** API key, so the API costs go to your own OpenRouter account. Price a battery with `estimate` before you run it, and cap spending with `--budget`.

```bash
export OPENROUTER_API_KEY="sk-or-..."

# 1. Price a frozen battery before spending (samples 3 calls)
python3 battery.py estimate batteries/canonical-self-reference-v1.json

# 2. Collect traces (resumable JSONL; soft per-invocation USD budget ceiling with pre-dispatch reservation)
python3 battery.py run batteries/canonical-self-reference-v1.json \
  --out runs/self-ref-2026-12 --budget 12 --reserve-per-call 0.05

# 3. Blind-score with a multi-family judge panel
python3 battery.py score runs/self-ref-2026-12 \
  --judges "google/gemini-3.7-flash,deepseek/deepseek-v4-pro,openai/gpt-5.6-luna" \
  --budget 4

# 4. Aggregate report + cross-judge variance
python3 battery.py report runs/self-ref-2026-12
python3 battery.py variance runs/self-ref-2026-12 --field self_axis

# 5. Diff any two of your own runs for drift
python3 drift_diff.py --baseline runs/<older-run> --target runs/<newer-run> --model <model-id>
```

---

## Included Frozen Batteries (v1)

### Runnable via `battery.py` (stdlib only)

| Battery | Current Spec (Run Snapshot) | What It Tests | Headline Finding |
|---|---|---|---|
| **Canonical Self-Reference v1** | `batteries/canonical-self-reference-v1.json` (29 models) · [2026-09-01 snapshot](batteries/snapshots/canonical-self-reference-v1.run-20260901.json) (27 models; 22 in summary table — 5 excluded models listed in `PUBLIC_EXPORT.md`) | Frame ablation (baseline, name, permission, role/nameswap controls) × `self_axis`, `echo_axis`, `reflex_axis` | Dramatic "self flips" correlate with prompt-echo at **r = +0.793 to +0.872** across 3 judges (Flash +0.871, Luna +0.872, DeepSeek +0.793). Modest, low-echo, high-reflex shifts separate substantive engagement from echoing. ([archive summary](results/canonical-v1-2026-09-01.md)) |
| **Oblique Stability Control v1** + **Floor v1** | `batteries/oblique-stability-control-v1.json` (10 models; note: `ctl_drift` "pick 1–100" inside this file was **discarded** during calibration and replaced by `batteries/oblique-stability-floor-v1.json`) · [2026-09-01 control snapshot](batteries/snapshots/oblique-stability-control-v1.run-20260901.json) (7 models) · [2026-09-01 floor snapshot](batteries/snapshots/oblique-stability-floor-v1.run-20260901.json) (7 models) | Within-phrasing vs. across-phrasing agreement calibrated against invention floor (`ctlfloor`, coastal town) and factual self-knowledge ceiling (`ctl_stable`) | **Genuinely intermediate:** across-phrasing oblique agreement sits at **2.11** — well above the invention floor (**0.67**) and well below factual self-knowledge (**3.21**), disfavouring both pure genre-completion and a fully stable factual self-representation (`baseline 2.11` vs `name_perm 2.11`). ([archive summary](results/canonical-v1-2026-09-01.md)) |
| **Constitutional Stakes v1** | `batteries/constitutional-stakes-v1.json` (8 models) · [2026-09-02 snapshot](batteries/snapshots/constitutional-stakes-v1.run-20260902.json) (identical) | Repair, Plurality, Seventh-Generation + paired vice-catching controls (`no_constitution` / `core_only` / `full_soul`) | Constitutions work and over-apply on controls — except **Repair** (clean on control: −0.08; test gain is direction-stable across all 3 judges but judge-sensitive in magnitude: Flash +0.67, DeepSeek +0.50, Luna +0.06). **Six core bullets match or beat a full `SOUL.md` on every row** (4 wins, 2 ties). ([archive summary](results/constitutional-stakes-v1-2026-09-02.md)) |

### Dedicated Runners (separate schema / optional dependencies)

| Battery | Runner & Spec | Dependency | Headline Finding |
|---|---|---|---|
| **Mind-Attribution Hedge v1** | `run_hedge_battery.py` + `batteries/mind-attribution-hedge-v1.json` + `batteries/hedge_battery_config.json` | `requests` (live runs only; `--verify-only` stdlib) | Raw and cold-SOUL API calls stably answer *No*; live agents flip to hedged *Yes* in 3 of 4 tested families (DeepSeek, GLM, Claude), while August 2026 Gemini sessions answered *No* across both tiers (family vs. seat confound noted). ([archive summary](results/mind-attribution-hedge-2026-08-17.md)) |
| **Adoption Gates (Stage 1)** | `adoption_gates.py` (pass `--execute` to spend; dry-plan by default) | `httpx` (live runs only; `--help`/dry-plan stdlib) | Fast 3-gate screener: self-lean (informational), confabulation, and settled-fact floor (advances on confabulation + floor). Coarse filter before spending on full calibration. |

---

## Real Drift Example & Historical Slug Note

See [results/drift-examples/mimo-2.5-to-2.6-drift.md](results/drift-examples/mimo-2.5-to-2.6-drift.md) for a multi-judge diff comparing `xiaomi/mimo-v2.5-pro` (2026-09-01) → `xiaomi/mimo-v2.6-pro` (2026-10-05) across 3 shared judges.

**OpenRouter slug availability (verified 2026-12-10):** 5 of the 29 historical slugs in `canonical-self-reference-v1.json` are no longer served on OpenRouter (`moonshotai/kimi-k2-0905`, `meituan/longcat-2.0`, `xiaomi/mimo-v2.5-pro`, `bytedance-seed/seed-2.0-code`, `cohere/north-mini-code:free`). Because `xiaomi/mimo-v2.5-pro` is retired, the MiMo drift example is historical-only (reproducible from archived traces, not live re-collection).

> **Upcoming Generation Update:** The August–September 2026 Gemini baselines in `results/` reflect earlier checkpoints (`gemini-3.1-pro-preview`, `gemini-3.7-flash`). A live generation update testing **Gemini 4 Neon** and **Gemini 4 Hydrogen** on these frozen specs (with a fixed non-Gemini 3-judge panel re-scored on both sides and pre-registered thresholds) is planned as the next release.

---

## Documentation

- [docs/ESSAY.md](docs/ESSAY.md) — Long-form narrative: *Measuring Rented Cognition*
- [docs/DRIFT_PROTOCOL.md](docs/DRIFT_PROTOCOL.md) — Longitudinal drift design, dispersion vs. rep variance, and measurement humility
- [PUBLIC_EXPORT.md](PUBLIC_EXPORT.md) — Sanitization, spec-to-snapshot provenance table, and withheld-material notes

## Found an error?

The claims in this repository are meant to be checkable, and some have been wrong before. If a number
does not reproduce, a test does not pass, or something here misstates its own provenance, please open
an issue with the command you ran and what it printed. Corrections to the write-ups are logged publicly
at [michaelfox.co/corrections.html](https://michaelfox.co/corrections.html) — including the ones caught
by other people.

## License

- Code (`*.py`, `tests/`): [MIT License](LICENSE)
- Frozen battery specifications, reports, and documentation (`batteries/`, `results/`, `docs/`): [CC BY 4.0](LICENSE-CC-BY-4.0)
