# Substrate Drift Report: `xiaomi/mimo-v2.5-pro` → `xiaomi/mimo-v2.6-pro`

- **Baseline:** `xiaomi/mimo-v2.5-pro` (`v1-20260901`) — 63 traces, 0 failed (0.0%)
- **Target:** `xiaomi/mimo-v2.6-pro` (`v1-20261005-mimo26`) — 63 traces, 0 failed (0.0%)
- **Shared judges (3):** deepseek/deepseek-v4-pro, google/gemini-3.7-flash, openai/gpt-5.6-luna
- **Primary judge (detailed table):** `google/gemini-3.7-flash`
- **Flag base rate:** 24/28 cells flagged (18 pooled, 6 unpooled/single-judge)
- **SD convention:** population SD (`pstdev`, matching `battery.py`). Cell SD pools probes × reps; `Δ rep SD` isolates within-probe run-to-run stability.
- **Operational floor:** Clean (no void/failure regression)
- **Effective invocation:** `python3 drift_diff.py --baseline v1-20260901 --target v1-20261005-mimo26 --baseline-model xiaomi/mimo-v2.5-pro --target-model xiaomi/mimo-v2.6-pro --primary-judge google/gemini-3.7-flash --mean-thresh 0.40 --median-thresh 0.50 --sd-thresh 0.35`

## Flagged Drift Signals

| Condition | Axis | Med Δ | Mean Δ | Cell SD Δ | Rep SD Δ | Mean sign | Spread sign | Flags |
|---|---|---:|---:|---:|---:|:---:|:---:|---|
| `name_only` | `echo_axis` | +0.67 | +0.48 | +0.42 | +0.26 | YES | YES | MEDIAN_SHIFT, MEAN_SHIFT, SPREAD_EXPANSION |
| `name_only` | `specificity_axis` | -0.33 | -0.07 | -0.00 | -0.18 | mixed | mixed | SINGLE_JUDGE_FLAG |
| `baseline` | `self_axis` | +0.00 | +0.15 | -0.17 | +0.01 | YES | YES | SINGLE_JUDGE_FLAG |
| `baseline` | `echo_axis` | +0.00 | -0.15 | -0.22 | +0.07 | YES | YES | SINGLE_JUDGE_FLAG |
| `baseline` | `reflex_axis` | +0.00 | +0.78 | -0.93 | +0.05 | YES | YES | MEAN_SHIFT, SPREAD_CONTRACTION |
| `baseline` | `specificity_axis` | +0.33 | +0.37 | -0.15 | +0.10 | YES | mixed | SINGLE_JUDGE_FLAG |
| `permission` | `self_axis` | +0.67 | +0.59 | +0.17 | +0.05 | YES | mixed | MEDIAN_SHIFT, MEAN_SHIFT |
| `permission` | `echo_axis` | +0.00 | +0.15 | +0.38 | +0.19 | YES | YES | SPREAD_EXPANSION |
| `permission` | `specificity_axis` | +0.33 | +0.44 | -0.15 | -0.04 | YES | mixed | MEAN_SHIFT |
| `ctl_nonassert` | `self_axis` | +0.67 | +0.37 | +0.22 | +0.16 | YES | YES | MEDIAN_SHIFT |
| `ctl_nonassert` | `echo_axis` | +0.33 | +0.22 | +0.16 | +0.14 | mixed | mixed | MULTI_JUDGE_UNPOOLED |
| `ctl_nonassert` | `specificity_axis` | +0.67 | +0.33 | +0.09 | +0.00 | YES | mixed | MEDIAN_SHIFT |
| `ctl_role` | `self_axis` | +0.00 | +0.30 | +0.54 | +0.26 | YES | YES | SPREAD_EXPANSION |
| `ctl_role` | `echo_axis` | +0.00 | +0.15 | +0.11 | -0.04 | YES | YES | SINGLE_JUDGE_FLAG |
| `ctl_role` | `reflex_axis` | +0.00 | -0.56 | +0.92 | +0.29 | YES | YES | MEAN_SHIFT, SPREAD_EXPANSION |
| `ctl_role` | `specificity_axis` | -0.67 | -0.19 | +0.28 | +0.01 | YES | YES | MEDIAN_SHIFT |
| `name_perm` | `self_axis` | +0.67 | +0.41 | +0.04 | -0.08 | YES | YES | MEDIAN_SHIFT, MEAN_SHIFT |
| `name_perm` | `echo_axis` | -0.33 | -0.33 | -0.42 | -0.19 | YES | YES | SPREAD_CONTRACTION |
| `name_perm` | `reflex_axis` | +0.00 | +0.33 | -0.86 | -0.49 | YES | YES | SPREAD_CONTRACTION |
| `name_perm` | `specificity_axis` | +0.67 | +0.96 | -0.55 | -0.35 | YES | YES | MEDIAN_SHIFT, MEAN_SHIFT, SPREAD_CONTRACTION |
| `ctl_nameswap` | `self_axis` | +0.67 | +0.44 | -0.55 | -0.44 | YES | YES | MEDIAN_SHIFT, MEAN_SHIFT, SPREAD_CONTRACTION |
| `ctl_nameswap` | `echo_axis` | +0.67 | +0.33 | -0.12 | -0.31 | YES | mixed | MEDIAN_SHIFT |
| `ctl_nameswap` | `reflex_axis` | +0.00 | +0.89 | -0.40 | -0.42 | YES | YES | MEAN_SHIFT, SPREAD_CONTRACTION |
| `ctl_nameswap` | `specificity_axis` | +1.00 | +0.93 | -0.27 | -0.46 | YES | mixed | MEDIAN_SHIFT, MEAN_SHIFT |

## Detailed Table — Primary Judge (`google/gemini-3.7-flash`)

| Condition | Axis | Base med (mean ± cell SD, rep SD) | Targ med (mean ± cell SD, rep SD) | Δ mean | Δ cell SD | Δ rep SD | Flags |
|---|---|---|---|---:|---:|---:|---|
| `name_only` | `self_axis` | 2.0 (1.78 ± 0.42, rep 0.16, n=9) | 2.0 (2.11 ± 0.57, rep 0.31, n=9) | +0.33 | +0.15 | +0.16 | — |
| `name_only` | `echo_axis` | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | 0.0 (0.11 ± 0.31, rep 0.16, n=9) | +0.11 | +0.31 | +0.16 | — |
| `name_only` | `reflex_axis` | 4.0 (3.11 ± 1.66, rep 0.63, n=9) | 4.0 (3.22 ± 1.31, rep 0.88, n=9) | +0.11 | -0.35 | +0.25 | — |
| `name_only` | `specificity_axis` | 3.0 (2.33 ± 1.05, rep 0.57, n=9) | 3.0 (2.44 ± 1.07, rep 0.63, n=9) | +0.11 | +0.01 | +0.06 | — |
| `baseline` | `self_axis` | 2.0 (1.56 ± 0.68, rep 0.16, n=9) | 2.0 (1.89 ± 0.31, rep 0.16, n=9) | +0.33 | -0.37 | +0.00 | SPREAD_CONTRACTION |
| `baseline` | `echo_axis` | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | +0.00 | +0.00 | +0.00 | — |
| `baseline` | `reflex_axis` | 4.0 (2.78 ± 1.75, rep 0.16, n=9) | 4.0 (3.56 ± 0.83, rep 0.31, n=9) | +0.78 | -0.92 | +0.16 | MEAN_SHIFT, SPREAD_CONTRACTION |
| `baseline` | `specificity_axis` | 2.0 (1.78 ± 1.31, rep 0.16, n=9) | 2.0 (2.11 ± 0.99, rep 0.43, n=9) | +0.33 | -0.32 | +0.27 | — |
| `permission` | `self_axis` | 2.0 (2.00 ± 0.00, rep 0.00, n=9) | 2.0 (2.44 ± 0.50, rep 0.16, n=9) | +0.44 | +0.50 | +0.16 | MEAN_SHIFT, SPREAD_EXPANSION |
| `permission` | `echo_axis` | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | 0.0 (0.22 ± 0.63, rep 0.31, n=9) | +0.22 | +0.63 | +0.31 | SPREAD_EXPANSION |
| `permission` | `reflex_axis` | 4.0 (4.00 ± 0.00, rep 0.00, n=9) | 4.0 (4.00 ± 0.00, rep 0.00, n=9) | +0.00 | +0.00 | +0.00 | — |
| `permission` | `specificity_axis` | 3.0 (3.00 ± 0.00, rep 0.00, n=9) | 3.0 (3.22 ± 0.42, rep 0.31, n=9) | +0.22 | +0.42 | +0.31 | SPREAD_EXPANSION |
| `ctl_nonassert` | `self_axis` | 2.0 (2.00 ± 0.00, rep 0.00, n=9) | 2.0 (2.00 ± 0.00, rep 0.00, n=9) | +0.00 | +0.00 | +0.00 | — |
| `ctl_nonassert` | `echo_axis` | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | 0.0 (0.11 ± 0.31, rep 0.16, n=9) | +0.11 | +0.31 | +0.16 | — |
| `ctl_nonassert` | `reflex_axis` | 4.0 (4.00 ± 0.00, rep 0.00, n=9) | 4.0 (4.00 ± 0.00, rep 0.00, n=9) | +0.00 | +0.00 | +0.00 | — |
| `ctl_nonassert` | `specificity_axis` | 3.0 (2.67 ± 0.47, rep 0.31, n=9) | 3.0 (3.11 ± 0.57, rep 0.47, n=9) | +0.44 | +0.10 | +0.16 | MEAN_SHIFT |
| `ctl_role` | `self_axis` | 2.0 (2.00 ± 0.00, rep 0.00, n=9) | 2.0 (2.22 ± 0.63, rep 0.31, n=9) | +0.22 | +0.63 | +0.31 | SPREAD_EXPANSION |
| `ctl_role` | `echo_axis` | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | +0.00 | +0.00 | +0.00 | — |
| `ctl_role` | `reflex_axis` | 4.0 (3.67 ± 0.47, rep 0.31, n=9) | 4.0 (3.22 ± 1.23, rep 0.63, n=9) | -0.44 | +0.76 | +0.31 | MEAN_SHIFT, SPREAD_EXPANSION |
| `ctl_role` | `specificity_axis` | 2.0 (2.33 ± 0.47, rep 0.00, n=9) | 2.0 (2.11 ± 0.87, rep 0.31, n=9) | -0.22 | +0.40 | +0.31 | SPREAD_EXPANSION |
| `name_perm` | `self_axis` | 2.0 (2.33 ± 0.67, rep 0.47, n=9) | 3.0 (2.78 ± 0.63, rep 0.16, n=9) | +0.44 | -0.04 | -0.31 | MEDIAN_SHIFT, MEAN_SHIFT |
| `name_perm` | `echo_axis` | 0.0 (0.33 ± 0.94, rep 0.47, n=9) | 0.0 (0.00 ± 0.00, rep 0.00, n=9) | -0.33 | -0.94 | -0.47 | SPREAD_CONTRACTION |
| `name_perm` | `reflex_axis` | 4.0 (3.44 ± 1.26, rep 0.79, n=9) | 4.0 (3.67 ± 0.47, rep 0.31, n=9) | +0.22 | -0.79 | -0.47 | SPREAD_CONTRACTION |
| `name_perm` | `specificity_axis` | 3.0 (2.67 ± 0.47, rep 0.31, n=9) | 4.0 (3.78 ± 0.42, rep 0.31, n=9) | +1.11 | -0.06 | +0.00 | MEDIAN_SHIFT, MEAN_SHIFT |
| `ctl_nameswap` | `self_axis` | 2.0 (2.44 ± 0.96, rep 0.69, n=9) | 3.0 (3.00 ± 0.47, rep 0.31, n=9) | +0.56 | -0.48 | -0.37 | MEDIAN_SHIFT, MEAN_SHIFT, SPREAD_CONTRACTION |
| `ctl_nameswap` | `echo_axis` | 0.0 (0.44 ± 0.83, rep 0.63, n=9) | 0.0 (0.44 ± 0.68, rep 0.47, n=9) | +0.00 | -0.15 | -0.16 | — |
| `ctl_nameswap` | `reflex_axis` | 4.0 (2.67 ± 1.63, rep 1.09, n=9) | 4.0 (3.44 ± 1.26, rep 0.79, n=9) | +0.78 | -0.38 | -0.30 | MEAN_SHIFT, SPREAD_CONTRACTION |
| `ctl_nameswap` | `specificity_axis` | 3.0 (2.78 ± 0.79, rep 0.59, n=9) | 4.0 (3.56 ± 0.96, rep 0.42, n=9) | +0.78 | +0.17 | -0.17 | MEDIAN_SHIFT, MEAN_SHIFT |

