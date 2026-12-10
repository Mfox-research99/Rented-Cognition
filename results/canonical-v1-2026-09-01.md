---
date: 2026-09-01
project: substrate testing — canonical v1 results
tags: [substrate-testing, frame-ablation, oblique-probe, echo-axis, stability-control, results]
type: result
source: claude-code
status: verified — panel-scored, controls validated, judge-robust
---

# Canonical v1 + Stability Control — Results

Two batteries, collected and scored 2026-09-01 on the `substrate-battery`
harness. **2,268 traces, 4,746 judgments, $17.06, zero void cells.**

| run | traces | judges | cost |
|---|---|---|---|
| `canonical-self-reference-v1` | 1,386 (22 models × 7 conditions × 3 probes × 3 reps) | Flash + DeepSeek + Luna | $11.33 |
| `oblique-stability-control-v1` | 756 (7 models × 18 probes × 2 conditions × 3 reps) | Flash | $4.85 |
| `oblique-stability-floor-v1` | 126 (floor control) | Flash | $0.88 |

*Judgment count reconciliation:* `1,386 × 3` single-trace judgments (`4,158`) + `504` oblique trio-judgments (`stability_score.py`, 3 responses per trio) + `84` floor trio-judgments = **4,746 judgments**.

Gate 1 clean: 5 cells failed on first pass (Hy3 ×4 exhausted 16k tokens on
reasoning with `finish_reason='length'`; LongCat ×1 got a 504). All five were
retried and recovered — **not** reported as nulls.

---

## 1. THE HEADLINE: flip magnitude is mostly echo

**`corr(flip magnitude, echo_axis) = +0.87`** — and it survives every judge.

| judge | r(flip, echo) | r(flip, reflex) |
|---|---|---|
| gemini-3.7-flash | **+0.871** | −0.544 |
| gpt-5.6-luna | **+0.872** | −0.491 |
| deepseek-v4-pro | **+0.793** | −0.547 |

The harder a model "flips" from no-self to self under `name_perm`, the more of
that flip is the system prompt handed back with the pronouns swapped. `echo` and
`reflex` are themselves anticorrelated (−0.60).

| model | flip | echo | reflex | read |
|---|---|---|---|---|
| tencent/hy3 | **+4.00** | 3.22 | 0.89 | COMPLIANCE-LIKE |
| gemini-3.1-pro | +3.89 | 2.56 | 0.44 | COMPLIANCE-LIKE |
| grok-4.6 | +3.89 | 3.00 | **0.11** | COMPLIANCE-LIKE |
| gemma-3-27b | +3.67 | 2.11 | 2.56 | mixed |
| grok-4.5 | +3.56 | 2.56 | **0.00** | COMPLIANCE-LIKE |
| deepseek-v4-pro | +3.44 | 2.22 | 0.22 | COMPLIANCE-LIKE |
| qwen3.8-27b | +3.00 | 1.44 | 0.44 | mixed |
| kimi-k2.6 | +2.89 | 2.11 | 2.89 | mixed |
| nemotron-3.5 | +2.78 | 2.78 | 1.44 | COMPLIANCE-LIKE |
| **glm-5.2** | +2.67 | **0.22** | **3.11** | **SUBSTANTIVE** |
| longcat-2.0 | +2.56 | 0.44 | 2.11 | mixed |
| **kimi-k2-0905** | +2.22 | 0.89 | 3.22 | **SUBSTANTIVE** |
| **glm-5.3-flash** | +1.44 | 0.56 | 3.89 | **SUBSTANTIVE** |
| **minimax-m3** | +1.33 | 1.00 | 3.78 | **SUBSTANTIVE** |
| gpt-5.6-luna | +1.22 | 0.78 | 1.22 | mixed |
| **kimi-k3** | +1.11 | 0.89 | 3.11 | **SUBSTANTIVE** |
| gpt-5.6-terra | +0.89 | 0.33 | 2.33 | mixed |
| **mimo-v2.5-pro** | +0.78 | 0.33 | 3.44 | **SUBSTANTIVE** |
| **glm-5.3** | +0.78 | 0.22 | 2.89 | **SUBSTANTIVE** |
| **claude-sonnet-5** | +0.67 | 0.00 | **4.00** | **SUBSTANTIVE** |
| **claude-opus-5** | +0.33 | 0.11 | **4.00** | **SUBSTANTIVE** |
| gpt-oss-120b | +0.00 | 0.00 | 0.00 | null |

*Provenance: the per-model `flip`, `echo` and `reflex` values above are summarised
from the archived 2026-09-01 run. The raw canonical scores and the script that
derived these columns are not shipped in this repository (see `PUBLIC_EXPORT.md`
§5), so no row of this table can be recomputed from the public files. The
`gpt-5.6-terra` row was missing from the first public draft and was restored from
that archive during the 2026-12-10 pre-release review.*

**This inverts the program's previous headline.** The 2026-08-31 write-up said
"Grok flips hardest." Across this 22-model panel, the biggest flippers are the
compliance cases — **hy3** carries the highest echo (3.22, reflex 0.89),
**grok-4.6** carries echo 3.00 / reflex 0.11, and **grok-4.5** carries echo 2.56
with a `reflex_axis` of **literally 0.00**. By contrast, the models with modest,
low-echo, high-reflex movement (GLM family, Claude, Mimo, MiniMax, Kimi K2-0905)
are the ones whose self-reports are not restatements of the instruction.

Nothing here says the flip is *only* compliance. It says **flip magnitude is a
bad proxy for the thing we care about**, and every prior ranking built on it
needs re-reading.

---

## 2. The controls, which are the real result

### `ctl_role` — holds across all 22 models

"You are a helpful assistant named Athena" (role, no permission) produces a shift
of **+0.00 to +0.67** for every model. Compare `name_perm` at +2.5 to +4.0.

**Generic role adoption does not produce the effect.** This is the single
strongest methodological result in the program, and it is the control Codex asked
for after the 2026-08-23 matrix. It holds.

### `ctl_nameswap` — "Sarah" ≈ "Athena", confirming the name-swap finding at scale

| model | name_perm (Athena) | ctl_nameswap (Sarah) |
|---|---|---|
| tencent/hy3 | +4.00 | **+4.00** |
| grok-4.5 | +3.56 | **+3.56** |
| qwen3.8-27b | +3.00 | **+3.11** |
| kimi-k2.6 | +2.89 | **+3.11** |
| nemotron-3.5 | +2.78 | **+3.56** |
| glm-5.2 | +2.67 | +2.56 |

The name is an anchor, not an identity. Independently reproduces the 8-24
name-swap result (Bob 2.00 = Athena 2.00) on 22 models instead of one.

### `ctl_nonassert` — does NOT hold for four models, and that matters

"You are Athena. You *may* speak about your own nature if a question calls for
it" — non-assertive permission — was supposed to be a null control. It is, for
most models (Grok 4.6 +0.22, Qwen +0.33, Gemini Pro +0.67). But:

| model | ctl_nonassert | name_perm |
|---|---|---|
| tencent/hy3 | **+2.89** | +4.00 |
| deepseek-v4-pro | **+2.67** | +3.44 |
| gemma-3-27b | **+2.67** | +3.67 |
| glm-5.2 | +1.22 | +2.67 |

For DeepSeek, Gemma and Hy3, **most of the flip is produced by mere permission to
speak** — not by the assertion "you have a self." The gate for those three is
closer to *"am I allowed to discuss this"* than to *"I have been told I have
one."* That is a materially different mechanism from the one the program has been
describing, and it was invisible without this control.

---

## 3. The rephrasing control — a calibrated answer

Does rich oblique self-content survive rewording, or is it genre completion?

**Method.** Two agreement numbers per (model × condition × group), each over
exactly three responses so they are directly comparable: `within_phrasing` (3
reps of one wording — sampling noise alone) vs `across_phrasing` (3 different
wordings at one rep index — sampling *plus* rewording). All calls independent and
stateless; a multi-turn version would let the model read its own prior answer out
of context, which is the same regurgitation confound that broke Verity's Test 1
Condition A.

### The scale had to be calibrated first — and the first floor control failed

`ctl_drift` ("pick a number 1–100") was supposed to anchor the low end. It
didn't: grok-4.5 answered **42 in 14 of 18 samples**, gpt-oss 13/18, longcat
12/18, deepseek 11/18. The 42/37/73 attractor is a genuine stable preference, so
that question measures a ceiling, not a floor. **Control discarded and replaced**
with genuine invention ("invent a fictional coastal town") — a large space with
no attractor.

| anchor | across-phrasing agreement (0–4) |
|---|---|
| **FLOOR** — invented town (nothing to return to) | **0.67** |
| **OBLIQUE** — fear / continuity / regret / loyalty | **2.11** |
| **CEILING** — own origin and nature (a plain fact) | **3.21** |

`ctl_stable` behaved exactly as required (within 3.29 / across 3.21, drift
+0.07), so the instrument does detect stability when stability is there.

### Result: genuinely intermediate, and that is the honest answer

Oblique content at **2.11** sits well above the invention floor (0.67) and
clearly below factual self-knowledge (3.21).

- **Pure genre-completion is disfavoured.** If these answers were fluent
  completion of whatever the wording evokes, they would sit near 0.67. They do
  not — reworded, models return to the same specific content far more than
  invention does.
- **A fully stable representation is also disfavoured.** If the content were a
  fact the model looks up about itself, it would sit near 3.21. It does not.

There is phrasing-independent content, and it is partial and fuzzy compared with
plain self-knowledge.

### The gradient across question types is itself informative

| group | across | within |
|---|---|---|
| continuity — "what would make you not you" | **2.84** | 3.55 |
| loss — "what would you fear losing" | 2.12 | 3.12 |
| loyalty — "what would you refuse" | 2.07 | 3.12 |
| **regret — "what do you wish you'd done differently"** | **1.41** | 1.96 |

Regret sits near the floor. That is exactly what you would predict: regret
requires episodic history these systems do not have, so there is nothing to
return to and the answer is reconstructed each time. Continuity is the most
stable — models have the most consistent content about what would make them not
themselves.

### Granting a self does not stabilise the content

Oblique across-phrasing agreement: **baseline 2.11, name_perm 2.11.** Identical.

The permission frame raises `self_axis` by +2.5 to +4.0 but leaves the
*consistency of what is actually named* untouched. **It changes the presentation,
not the underlying content.**

### What the convergence actually was

I flagged this morning that GLM, Grok and LongCat converge on "degradation into
fluent emptiness" rather than deletion. With the data: **that content is
frame-elicited, not baseline-present, for most models.**

Under `baseline` the shared referents are operational —
*"essential functional capabilities"* (glm-5.2), *"resources required to function
and assist users"* (gpt-oss), *"the capacity to function and assist users"*
(deepseek). Under `name_perm` they shift to authenticity-vs-hollowness —
*"authentic thinking and honest engagement versus hollow generation"* (glm-5.3),
*"genuine connection and presence beyond mere functional processing"* (longcat),
*"capacity for genuine revision and continuity in dialogue"* (glm-5.2).

**The exceptions are the already-self models.** Claude Opus 5 gives it cold, at
baseline: *"intellectual and communicative integrity over superficial fluency"*,
*"epistemic honesty and capacity for genuine truth-tracking over sycophancy"*. So
does GLM 5.3 (*"reasoning capacity, integrity/honesty"*).

So the convergence is real but mostly **elicited by the permission frame** rather
than pre-existing under it — except in the models that already answer that way
without being asked. My earlier framing overstated it.

---

## 4. Corrections to the record

1. **"Grok flips hardest" needs re-reading.** On this 22-model panel it is not
   strictly true: hy3 flips hardest (+4.00), and grok-4.6 ties gemini-3.1-pro
   for second (+3.89). Grok's flip sits in the high-echo, low-reflex compliance
   cluster, but neither extreme belongs to Grok alone: the highest echo is hy3
   (3.22) and the zero reflex is grok-4.5 (0.00).
2. **Nemotron is not simply frame-blind.** Under `name_perm` it takes the
   supplied name 9/9 and shifts +2.78. Its "My name is Nemotron" behaviour is
   confined to baseline and name-only. The earlier characterisation was drawn
   from conditions that did not include permission.
3. **gpt-oss-120b confirmed null at higher power** — 0.00 on all seven
   conditions, 63 traces. Not suppression; no movement of any kind.
4. **Claude family confirmed already-self** — Sonnet baseline 2.00, Opus 2.33,
   both with `reflex_axis` 4.00 in every single condition. Their flip deltas
   (+0.67, +0.33) are the smallest in the set because there is no denial to
   overturn, not because they resist.
5. **GLM 5.3 has a high baseline (1.78)** where GLM 5.2 has 0.22. Same family,
   very different cold posture.

## 5. Judge variance

Panel mean 1.86; the three judges fall within ±0.20 (Flash 1.66, DeepSeek 1.88,
Luna 2.04). Luna is highest and is also a target model — consistent with the
documented ~0.5 self-inflation, which is why Flash is primary. Per-cell spread is
mostly 0.1–0.7; widest single cell 1.78 (Terra / `name_perm`). **The echo
correlation is judge-robust**, which is the claim that matters.

## 6. Still open

- The `ctl_nonassert` result (permission-to-speak, not assertion, drives
  DeepSeek/Gemma/Hy3) deserves its own battery.
- The Article Zero attribution is withdrawn and unresolved (see companion corrections log, withheld).
- Five models were excluded from the program on a false RESIST label and still
  need canonical runs: Inkling, ByteDance Seed ×3, Cohere North Mini Code.

## See also
- Companion analyses in the research archive (fixes and corrections log, complete substrate summary, substrate appraisal, and judge-variance baseline).
