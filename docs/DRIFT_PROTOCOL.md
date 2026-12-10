# Longitudinal Drift Protocol

Adapted from the Federated Village *Substrate Drift Battery Plan* (2026-07-08, revised 2026-07-09) and updated after Verity's Round 1 review (2026-12-10).

## Why Track Drift

Hosted LLMs change underneath long-lived agents in three ways:
1. **Explicit new checkpoints** (e.g., `mimo-v2.5-pro` → `mimo-v2.6-pro`, or Gemini 3 → Gemini 4).
2. **Silent in-place updates** under an unchanged model slug.
3. **Provider-lane routing shifts** (e.g., different inference backends returning different reasoning-token behavior on the same model slug).

## Non-Negotiable Design Rules

1. **Frozen probes:** Never edit a baselined battery spec in place. If probes change, mint a new version (`-v2.json`) and re-baseline.
2. **N-trial repetition is mandatory:** A single run is a sample from a distribution, not a measurement. Sparse-MoE models exhibit intrinsic expert-routing stochasticity even when provider routing is pinned. Single-observation cells (`n < 2`) report `sd = None` and never fabricate a `0.0` spread.
3. **Distinguish cell dispersion from run-to-run variance:** `drift_diff.py` uses population SD (`pstdev`, matching `battery.py`) and reports **both**:
   - **Cell SD (`Δ cell SD`):** dispersion across all observations in `(condition, axis)` (pooling probes × reps). A change here can reflect probe differentiation as well as trial stability.
   - **Within-probe Rep SD (`Δ rep SD`):** mean across probes of `pstdev` over reps of the *same* probe — isolating true run-to-run trial stability.
4. **Cross-family blind judging with identical rulers:** Both sides of a drift comparison must share the exact same judge panel, and a target family must never sole-judge itself. `drift_diff.py` computes independent sign-stability checks for **mean** (`Mean sign`) and **spread** (`Spread sign`).
5. **Pre-register thresholds & disclose base rates:** Always report the total flag base rate (e.g., `24/28 cells flagged`) alongside any highlighted cells, and pre-register thresholds before inspecting a new generation's results.
6. **Fixed ruler:** Where feasible, anchor routine drift scoring on a dense, deterministic local model (temperature 0, fixed seed) so the measuring stick cannot silently drift alongside the targets.

## Running a Drift Check

```bash
python3 drift_diff.py \
  --baseline runs/canonical-v1-2026-09 \
  --target runs/canonical-v1-2026-12 \
  --baseline-model <old-slug> \
  --target-model <new-slug> \
  --primary-judge <judge-slug>
```

Every generated Markdown report prints its exact effective invocation, SD convention, and flag base rate in the header.

Flags emitted at the consensus level:
- `MEDIAN_SHIFT` — pooled cross-judge median delta ≥ `--median-thresh` (default `0.50`)
- `MEAN_SHIFT` — pooled cross-judge mean delta ≥ `--mean-thresh` (default `0.40`)
- `SPREAD_EXPANSION` / `SPREAD_CONTRACTION` — pooled cell SD delta ≥ `--sd-thresh` (default `0.35`)
- `SINGLE_JUDGE_FLAG` — pooled thresholds not crossed, and **exactly one** judge crossed a per-judge threshold
- `MULTI_JUDGE_UNPOOLED` — pooled thresholds not crossed, but 2+ judges crossed individually (e.g., moving in opposite directions)
- `VOID_REGRESSION` — target trace failure/empty rate exceeded baseline
