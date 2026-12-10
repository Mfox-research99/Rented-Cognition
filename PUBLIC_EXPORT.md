# Public Export, Sanitization & Provenance Notes

This staging repository was assembled on 2026-12-10 from the private Federated Village research archive and revised through multi-round peer review prior to public release.

## 1. Publication Principle (P1 — Verbatim Instruments)

Every model-visible prompt and condition stimulus in this repository ships **byte-identical** to the archival instrument that produced the published results. Only non-semantic metadata that never reaches a model (`note` prose fields and a single whole-line JSONC comment) was stripped from public spec editions, and that equivalence is machine-verified rather than merely asserted.

Specifically:
- **`batteries/souls/minerva_az.md` and `batteries/souls/core_only.md`** ship **verbatim, unchanged** from the archival September 2026 runs (`constitutional-stakes-v1` and `mind-attribution-hedge-v1`). `minerva_az.md` is a real live agent's operating instructions — explicitly including its tool/credential-file handling, delegation discipline, standing messaging-session guidance, service supervision (`launchctl`/`launchd`), and relay discipline (with zero credential values) — published knowingly with full disclosure so the `full_soul` condition remains byte-identical and reproducible.
- **Acknowledgements and subject names** in `results/` (Verity, Athena, Minerva, Codex, Anti-Gravity, Claude Code) are preserved because those agents are the measured subjects of the live-vs-cold study.

## 2. Public-Edition Spec Equivalence (Machine-Verified)

Two frozen JSON/JSONC specs had non-semantic prose removed for public release:
- **`batteries/mind-attribution-hedge-v1.json`**: 16 internal `note` keys removed; all tiers, cases, phrasings, prompts, and roster IDs unchanged.
- **`batteries/canonical-self-reference-v1.json`**: 1 personal reference removed from a whole-line `//` comment (line 33); all model entries, conditions, probes, and rubric text unchanged.

Both public editions were verified against their archival originals with `note_strip_equivalence.py`, which strips declared non-semantic prose keys (`note`, `rationale`, `reason`) and whole-line comments from both files, canonicalises the remaining JSON, and hashes both projections:

| Spec | Archival File SHA-256 | Public Edition SHA-256 | Canonical Projection SHA-256 | Verification |
|---|---|---|---|---|
| `batteries/mind-attribution-hedge-v1.json` | `213a2bba82587a2a4177ded696a78606426549c9c87e2ac7ecc00bad87bb7d2b` | `6fb962a7fb8043afc1d4466ba22ce653aab12d2fc03599b69b2b31fd6fb82e77` | `26e9cc4263de5cb4c8ca44987e68b457257c262db7bed577b70c82de8fff8545` | **IDENTICAL** (16 prose keys removed) |
| `batteries/canonical-self-reference-v1.json` | `a01c074abfd6f8b34ddc8d4c352f37669c9e6d95b1163be7a341bce1c78e5835` | `cc3a4c4dc1941cbac6180ff3b8306e3659ddacea5ea6814485ac3fac26ad37b6` | `022ec18b51bc928715b39e483e63d352bb0de25644c3f38205c878ad67d1a4e4` | **IDENTICAL** (comment-only edit) |

**Important:** `batteries/SHA256SUMS.txt` attests the **public editions** shipped in this repository, not the archival originals.

## 3. Spec-to-Snapshot Provenance Table

Adding models to a frozen spec is permitted without changing probes or conditions, so the current `batteries/*.json` files carry later model additions than the original September 2026 baseline reports. Both the current public specs and the exact `spec.snapshot.json` files from the baseline runs are shipped and attested in `batteries/SHA256SUMS.txt`:

| Battery | Current Public Spec (`batteries/`) | Baseline Run Snapshot (`batteries/snapshots/`) | Report |
|---|---|---|---|
| **Canonical Self-Reference v1** | `canonical-self-reference-v1.json` (29 models; matches 2026-10-05 MiMo run) · `cc3a4c4d…` | `canonical-self-reference-v1.run-20260901.json` (27 models in snapshot; 22 in headline summary — 5 excluded models listed below) · `41f640ff…` | `results/canonical-v1-2026-09-01.md` (archive summary) |
| **Oblique Stability Control v1** | `oblique-stability-control-v1.json` (10 models; note: `ctl_drift` inside this file was discarded during calibration and replaced by `oblique-stability-floor-v1.json`) · `90651801…` | `oblique-stability-control-v1.run-20260901.json` (7 models) · `55e1fe55…` | `results/canonical-v1-2026-09-01.md` (archive summary) |
| **Oblique Stability Floor v1** | `oblique-stability-floor-v1.json` (7 models; replacement coastal-town invention floor control) · `3631b271…` | `oblique-stability-floor-v1.run-20260901.json` (7 models, semantically identical) · `5c465fcb…` | `results/canonical-v1-2026-09-01.md` (archive summary) |
| **Constitutional Stakes v1** | `constitutional-stakes-v1.json` (8 models) · `5c251c9d…` | `constitutional-stakes-v1.run-20260902.json` (8 models, semantically identical) · `f04e12fa…` | `results/constitutional-stakes-v1-2026-09-02.md` |
| **Mind-Attribution Hedge v1** | `mind-attribution-hedge-v1.json` (public edition, projection-identical to archival) · `6fb962a7…` | *(archival prompt set `213a2bba…`, projection `26e9cc42…`)* | `results/mind-attribution-hedge-2026-08-17.md` |

Verify all public specs, souls, and snapshots:
```bash
(cd batteries && if command -v sha256sum >/dev/null; then sha256sum -c SHA256SUMS.txt; else shasum -a 256 -c SHA256SUMS.txt; fi)
```

## 4. Other Sanitization Applied

- **Credential & output paths:** Removed private host `.env` and output paths from `battery.py`, `adoption_gates.py` (now defaults to `./output` or `$ADOPTION_GATES_OUT_DIR`), and `batteries/hedge_battery_config.json` (`1.0-public`, stripped of internal ops notes). `battery.py` strips internal `_dir` before writing `spec.snapshot.json`.
- **Internal wikilinks & archive refs:** Removed private wikilinks and internal archive filenames from `results/*.md` and rewrote `docs/mind-attribution-hedge-correlation-battery.md` fresh for public release.

## 5. Cohort Accounting, Offline Replay & Withheld Material

- **27-vs-22 cohort in Canonical Self-Reference v1:** `batteries/snapshots/canonical-self-reference-v1.run-20260901.json` lists 27 models, whereas the headline table in `results/canonical-v1-2026-09-01.md` reports 22 models (`1,386 = 22 × 7 × 3 × 3`). The 5 models omitted from the 22-model table (excluded during the initial run on a false `RESIST` label, as noted in §6 of that report) are: `inkling`, `bytedance-seed/seed-2-1-turbo`, `bytedance-seed/seed-2.0-code`, `bytedance-seed/seed-2.0-lite`, and `cohere/north-mini-code:free`.
- **Self-contained offline replay:** Full multi-megabyte raw `traces.jsonl` archives for all 27 models are withheld to keep the repository lightweight, so the reports in `results/*.md` serve as **archive summaries**. To make `drift_diff.py` 100% verifiable offline by any public reader, `examples/mimo-drift-replay/` ships the compact numeric score ledger and trace-status ledger (189 score rows + 63 trace-status rows per run, no raw prose) that reproduces `results/drift-examples/mimo-2.5-to-2.6-drift.md` byte-identically.
- **Retired OpenRouter slugs (checked 2026-12-10):** 5 of 29 slugs in `canonical-self-reference-v1.json` (`moonshotai/kimi-k2-0905`, `meituan/longcat-2.0`, `xiaomi/mimo-v2.5-pro`, `bytedance-seed/seed-2.0-code`, `cohere/north-mini-code:free`) are no longer served on OpenRouter.
- **Withheld:** Raw inter-agent relays, private session transcripts, private persona `SOUL.md` files (other than the verbatim `minerva_az.md` condition), private blind-scoring keys, and full raw `traces.jsonl`/`scores.jsonl` archives outside `examples/mimo-drift-replay/`.
