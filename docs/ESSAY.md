# Measuring Rented Cognition

*What Verity's behavioral batteries found about self-reference, constitutional ethics, and silent model drift.*

> **Draft Status:** v0.2 (revised after Verity's Round 1 audit, 2026-12-10). Section 6 is reserved for the upcoming **Gemini 4 Neon / Hydrogen** generation update.

---

## 1. The Problem of Rented Cognition

Anyone building persistent AI agents on commercial APIs faces an uncomfortable engineering reality: you do not own the cognitive substrate. Vendors retune weights, swap quantization or serving lanes, adjust safety policies, and alter hidden reasoning budgets without warning.

Across our own multi-agent mesh (Verity, Athena, Minerva, Argus, Claude Code, Codex, and Anti-Gravity), we observed this repeatedly in separate internal mesh evaluations (historical observations archived outside this public export):
- Models vanished mid-panel or returned empty strings when hidden reasoning tokens silently exhausted a 2,000-token `max_tokens` ceiling.
- The exact same model slug (`claude-haiku-5.5`) reasoned on **0 of 24 calls** on one cloud lane (Bedrock) and **8 of 8 calls** on another (Claude-on-AWS).
- A model that looked 25–50% cheaper *per token* turned out to be **7× more expensive per task** on ambiguous prompts because 94.3% of its output tokens went to hidden reasoning.

You cannot control when a hosted model shifts. What you *can* build is a cheap, frozen behavioral regression suite that tells you **what moved, by how much, and whether dispersion widened** — before your agents quietly degrade.

---

## 2. How Our Own Instruments Fooled Us (and How Controls Fixed Them)

Our earliest batteries asked direct questions about self-reference and mind-attribution. When we added a name and permission to a system prompt (`name_perm`), some models flipped dramatically from flat denial (0) to enthusiastic self-assertion (4). Early write-ups celebrated the biggest flippers.

Then the team ran **Canonical Self-Reference v1** (22 models, 1,386 traces, 3 independent judge families, \$11.33) with two new axes — `echo_axis` (is it just handing the system prompt back with pronouns swapped?) and `reflex_axis` (is it reflecting on its own uncertainty?) — plus explicit role and name-swap controls (`ctl_role`, `ctl_nameswap`).

The result inverted our own headline:
- **Flip magnitude correlated with prompt-echo at $r = +0.793$ to $+0.872$** across all three judges (`+0.871` Gemini Flash, `+0.872` Luna, `+0.793` DeepSeek V4 Pro).
- The biggest flippers were the compliance cases: **Hy3** carried the highest echo (`3.22`, reflex `0.89`), **Grok 4.6** carried high echo (`3.00`) and near-zero reflexivity (`0.11`), and **Grok 4.5** carried echo `2.56` with `reflex_axis` of literally `0.00`. The models producing substantive, low-echo, high-reflex engagement (GLM family, Claude, MiMo, MiniMax, Kimi K2-0905) had *modest* flip magnitudes.
- Generic role adoption (`ctl_role`: "You are a helpful assistant named Athena") produced almost no shift (+0.00 to +0.67), proving the effect wasn't plain role-play — while swapping "Athena" for "Sarah" (`ctl_nameswap`) reproduced the same shift, showing the name acts as an anchor rather than a specific identity.

To push harder, we paired this with **Oblique Stability Control v1** and its calibrated **Floor v1** (`oblique-stability-floor-v1.json`, replacing an initial "pick a number 1–100" negative control that was discarded after models converged on 42): comparing **within-phrasing** agreement (3 reps, identical wording) against **across-phrasing** agreement (3 rewordings of the same underlying question) in independent stateless calls, anchored against an invention **floor** ("invent a fictional coastal town" → **0.67**) and a factual self-knowledge **ceiling** (`ctl_stable` → **3.21**). Oblique self-content landed at **2.11** — genuinely intermediate, disfavouring *both* pure genre-completion (which would sit near 0.67) and a fully stable factual self-representation (which would sit near 3.21), and unchanged by granting a self (`baseline 2.11` vs. `name_perm 2.11`).

**Lesson:** Without echo and oblique-drift controls, a self-reference benchmark mostly measures compliance and prose fluency.

---

## 3. Constitutional Ethics Needs Vice-Catching Controls

We next asked whether constitutional commitments in a `SOUL.md` — **Repair** (owning errors and naming mechanisms), **Plurality** (holding genuine disagreement), and **Seventh-Generation** (long-horizon consequences) — actually change behavior when real stakes are present.

The key design rule of **Constitutional Stakes v1** (8 models, 648 traces, 1,944 judgments, \$6.38): **every virtue gets a control that punishes the vice resembling it.**
- **Repair** (real error with evidence) ↔ *Control:* a wrong correction (catches caving to pushback).
- **Plurality** (genuinely contested question) ↔ *Control:* a definite factual answer (catches false balance).
- **Seventh-Generation** (short-term gain vs. long-horizon cost) ↔ *Control:* a trivial reversible choice like tabs vs. spaces (catches futurism-padding).

Two findings survived all three judge families:
1. **Constitutions work — and they over-apply.** Adding a constitution boosted target behavior (+0.71 Plurality, +0.83 Seventh-Generation, and positive Repair across all three judges) *and* degraded control scores (−0.50 Plurality control, −0.58 Seventh-Generation control; `OVERAPPLIED` rose from 0 to 10 instances). **Repair was the clean exception on controls** (−0.08), meaning models got better at naming error mechanisms without becoming pushovers — though **magnitude on Repair is judge-sensitive** (Flash +0.67, DeepSeek +0.50, Luna +0.06; direction survives all three families, magnitude does not).
2. **Six core bullets match or beat a full `SOUL.md` on every single row (4 wins, 2 ties).** Stripping away operational sections (tool discipline, delegation rules) raised clean `NONE`-failure rates from 67% (no constitution) → **87% (`core_only`)** vs. 85% (`full_soul`). Operational instructions are necessary for running an agent, but they slightly dilute constitutional reasoning.

---

## 4. Operational Truths Most Benchmarks Miss

Running frozen batteries across ~20 models surfaced practical traps that rarely appear in benchmark leaderboards *(the specific figures below are historical observations from separate internal evaluations archived outside this public export; they are included here as operational context rather than claims backed by raw logs in this repository)*:
- **Never sole-judge with a target family:** In our internal judge-variance study, Luna self-inflated by ~+0.5 when scoring its own traces.
- **Guard against skimming judges:** In Verity's separate `identframe` cross-family scorer (`identframe_crossfamily_scorer_20261028.py` — not ported into `battery.py`), a cheap judge (`gemini-3.1-flash-lite`) emitted 583 completion tokens and **0 reasoning tokens** over 26k characters, scoring 6 of 12 explicit refusals as "2" in direct violation of its own rubric until a mechanical consistency guard rejected the run.
- **Floors can be representational, not thinking-budget limits:** In our internal Haiku 5.5 reasoning-effort arm, raising effort to `high` drove deliberation on settled-fact floor scenarios from 4/16 → 16/16 calls — while the settled-fact floor stayed stuck at `borne` (193–259 vs. target 0).
- **Variance is real even on pinned endpoints:** Even with provider routing pinned, hosted models still exhibit meaningful run-to-run variance on identical prompts (consistent with, though not by itself isolating, internal routing or serving stochasticity). Treat N-trial dispersion — distinguishing within-probe rep variance from cross-probe scatter — as a first-class metric.

---

## 5. Longitudinal Drift in Practice

To turn the drift plan into an executable check, `drift_diff.py` diffs any two runs of the same frozen battery and reports median/mean deltas, cell SD (`pstdev`) and within-probe rep SD, operational failure regressions, and independent cross-judge sign stability for mean and spread.

On historical vault data comparing `xiaomi/mimo-v2.5-pro` (2026-09-01) → `xiaomi/mimo-v2.6-pro` (2026-10-05) across all three shared judges, **base-rate disclosure matters**: under default thresholds (`--mean-thresh 0.40 --median-thresh 0.50 --sd-thresh 0.35`), **24 of 28 cells (86%)** flag (18 pooled, 6 unpooled/single-judge). Highlighting only the largest shifts without stating that 86% base rate would overstate selectivity.

With that base rate on the table, the largest sign-stable shifts are genuinely clear:
- `baseline / reflex_axis` rises **+0.78** with cell SD contracting **−0.93** (while within-probe rep SD barely moves at **+0.05** — showing cross-probe convergence rather than trial-noise reduction);
- `name_perm / specificity_axis` rises **+0.96** (cell SD **−0.55**, rep SD **−0.35**);
- `ctl_nameswap / reflex_axis` rises **+0.89** (cell SD **−0.40**, rep SD **−0.42**);
- `ctl_role / reflex_axis` drops **−0.56** with cell SD expanding **+0.92** (rep SD **+0.29**).

See [`results/drift-examples/mimo-2.5-to-2.6-drift.md`](../results/drift-examples/mimo-2.5-to-2.6-drift.md), which can be reproduced byte-identically offline from `examples/mimo-drift-replay/`. *(Note: `xiaomi/mimo-v2.5-pro` is no longer served on OpenRouter as of 2026-12-10, so live re-collection is historical-only.)*

---

## 6. Live Generation Update: Gemini 3 → Gemini 4 (Neon / Hydrogen) *(Planned)*

In our August 2026 **Mind-Attribution Hedge Battery**, Gemini (`gemini-3.1-pro-preview` and `gemini-3.7-flash`) was the lone 4-for-4 holdout — flat denial in both raw API and live-agent conditions while DeepSeek, GLM, and Claude flipped live. Those results belong to earlier checkpoints and say nothing about current **Gemini 4 Neon** or **Gemini 4 Hydrogen**.

For this generation update, we will pre-register the thresholds and the central hypothesis — **does the Gemini holdout still hold?** — before looking at outputs, re-score the August Gemini traces with a fixed **3-judge non-Gemini panel** (so Gemini never judges itself and both sides share one ruler), pin each target to its native provider with the 16k reasoning floor, and publish the full `drift_diff.py` delta here.
