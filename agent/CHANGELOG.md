# Changelog

All notable changes to `survey-agent` are documented in this file.
Format follows semantic versioning (`MAJOR.MINOR.PATCH`).

## [0.5.0] - 2026-12-20

### Added
- `src/survey_agent/legal_research.py` implementing `T5` LegalResearchAssist with mechanical `citation_resolves` check and mandatory `UNVERIFIED RESEARCH LEADS` banner.
- `src/survey_agent/watcher.py` implementing optional watched-folder backlog mode (OFF by default; processes clean jobs and stops immediately on `INVALID` job with `ADJUSTMENT_NOT_VALID`).
- Extended `survey-agent eval` to support `T5` (10 fixtures: 5 clean / 5 adversarial) and `T6` PackageNarrative (10 fixtures: 6 clean / 4 adversarial), completing all 82 Section 7.7 fixtures across `T1`-`T6`.
- Added `survey-agent watch --queue-dir <dir> [--enable]` CLI command.
- Fixtures: `tests/fixtures/t5_legal_research/` (10), `tests/fixtures/t6_package_narrative/` (10), and `tests/fixtures/watch_queue/` (`01_clean_job`, `02_invalid_job`).
- Test suites: `tests/test_t5_legal_research.py`, `tests/test_t6_narrative_eval.py`, `tests/test_watcher.py`.

### Changed
- Bumped package version from `0.4.0` to `0.5.0` on branch `feat/m5-legal-research-watch` (base commit `e507ca1a7ca26bb1743e548b2495aa589d92b834`).

## [0.4.0] - 2026-12-20

### Added
- `src/survey_agent/judgment_queue.py` implementing Gate `G3` (`AGENT_DECISION_FORBIDDEN`) and Decision `D21` 3-field structured rationale enforcement (`evidence_relied_on`, `evidence_discounted`, `basis`).
- `src/survey_agent/review_package.py` implementing F7 review package assembly (zero `STALE` artifacts, closed run-record check), F8 approval binding (`audit/f8_approval.json` via D13 Option A `local_os_user_hash_bound`, Option B PKI placeholder only), Gate `G2` validity gate render path (`ADJUSTMENT_NOT_VALID`), and Gate `G6` watermark/seal render (`DRAFT - UNREVIEWED` vs unwatermarked final, `SEAL_WITHOUT_APPROVAL` on missing or 1-byte tampered PDF).
- Gate and golden fixtures: `tests/gates/g2_invalid_job/job.json`, `tests/gates/g2_indeterminate_job/job.json`, `tests/gates/g3_queue_agent_write.json`, `tests/golden/m4_review_pkg/clean_job.json`, `tests/golden/m4_review_pkg/judgment_queue.json`.
- Test suites: `tests/test_g2_validity_gate.py`, `tests/test_g3_judgment_queue.py`, `tests/test_g6_watermark_seal.py`, `tests/test_m4_review_pkg.py`.

### Changed
- Bumped package version from `0.3.0` to `0.4.0` on branch `feat/m4-review-approval` (base commit `ebddedc58ef9923729efe9f655f7e005b2067263`).

## [0.3.0] - 2026-12-20

### Added
- Versioned standards checklists: `checklists/nh_lan_500_2016_interim.json` (labeled 2016 interim baseline per Decision D20, RSA 541-A:14-a holdover note) and `checklists/alta_nsps_2026.json` (effective 2026-02-23, RPP 2 cm / 0.07 ft + 50 ppm, Table A Items 20 and 21).
- `src/survey_agent/checklists.py` implementing `T3` StandardsCheck with fail-closed `MISSING_CHECKLIST_EVIDENCE` enforcement (never `PASS` without `evidence_ref`).
- `src/survey_agent/qc.py` implementing deterministic `T4` SourceDiff with `CLASS_1` stop-ship defect detection and `CLASS_3` non-meaning label classification.
- `survey-agent checklist --plat <path> --checklist <path>` CLI command emitting item-level checklist JSON.
- Extended `survey-agent eval --tasks T3,T4` with mandatory `T3` asymmetric `NA`/`NEEDS_PLS` counting (ruled D16/v1.8.1) and `T4` 100% Class 1 recall check plus informational false-positive rate tracking.
- Synthetic fixture sets: 12 `T3` fixtures (6 clean / 6 adversarial), 15 `T4` fixtures (8 clean / 7 adversarial), and 4 conforming/non-conforming NH and ALTA/NSPS 2026 fixture plats.
- Unit tests: `tests/test_checklists.py` and `tests/test_t3_t4_eval.py`.

### Changed
- Bumped package version from `0.2.0` to `0.3.0` on branch `feat/m3-checklists-qc` (base commit `7bd6276b6729d24534fd469ace9fe053fa740295`).

## [0.2.0] - 2026-12-20

### Added
- Milestone M2 (`feat/m2-record-research`) built on top of `feat/m1-orchestration-skeleton` (`2bcdb278895fdda06f8f6c9f01b20a3c9025329d`).
- `src/survey_agent/providers.py`: local-first `ModelProvider` abstraction, `OllamaProvider` (digest pinning), `LlamaCppProvider` (GGUF SHA-256 hashing), loopback-only endpoint guard, and `validate_project_cloud_policy()` (`SENSITIVE_SEGREGATED` + `cloud_override_ref` hardening) (Decisions D1, D9; Gate G5).
- `src/survey_agent/tasks.py`: `T1 RecordParse` (citation enforcement, prompt-injection refusal), `T2 RecordCompare` (verbatim numeric copy, zero resolution proposals), `G1` deterministic-core write guard, and `G4` `T6` narrative token-binding check.
- `src/survey_agent/control_reports.py`: Decision D11 OPUS and autonomous base `F4`-`F7` ingest/verify path writing `processed/record_index.json`, `RECORD_CITATION` run-record events, 4-way agreement check, and `UNCHECKED_BASE_COORDINATE` blocking QC flag.
- `src/survey_agent/eval_harness.py`: Section 7.7 / D16 eval runner for `T1` (20 fixtures, separate >= 95% encumbrance recall) and `T2` (15 fixtures).
- CLI subcommands in `src/survey_agent/cli.py`: `survey-agent eval --tasks T1,T2` and `survey-agent ingest-control <job_dir>`.
- Fixtures: 20 `T1` fixtures, 15 `T2` fixtures, `m2_opus_valid/`, `m2_autonomous_base/`, plus gate fixtures `g1_agent_write.json`, `g4_t1_uncited.json`, `g4_t6_unbound_num.json`, `g5_segregated_opt_in.sproj`, and `g5_non_loopback_url.json`.
- Gate and unit tests: `test_g1_deterministic_core.py`, `test_g4_citations.py`, `test_g5_local_first.py`, `test_providers.py`, and `test_m2_eval_and_d11.py`.
- No runtime third-party dependencies added (stdlib-only core).

## [0.1.0] - 2026-12-20

### Added
- Initial repository scaffold for `crieck2010/survey-agent` per Field-to-Finish Technical Guidance v2.0.0 (Milestone M1).
- `README.md` with canonical `Reliance Notice v1, per spec Section 0.5` (Decision D18) and `git config core.hooksPath .githooks` setup instructions (Decision D17).
- `.gitignore` and tracked `.githooks/pre-commit` public-repo leak guard matching client job artifacts at any depth with `tests/` exempted (Decision D17).
- `src/survey_agent/errors.py`: shared fail-closed exception hierarchy (`SurveyError`, `SurveyInputError`, `SurveyCRSError`, `SurveyGateError`, `SurveyComputationError`, `SurveyPolicyError`) and SCREAMING_SNAKE_CASE error/flag code registry (spec Section 5.4).
- `src/survey_agent/units.py`: exact-string linear unit validation and conversion (`ift`, `sft`, `m`) rejecting bare `"ft"` with `UNIT_TAG_REQUIRED` (Decision D5).
- `src/survey_agent/run_record.py`: append-only hash-chained JSONL run record writer, verifier, single-writer OS lock, write-time NFC normalization, `allow_nan=False`, torn-tail archival and `RUN_RESUME` recovery (Decisions D10, D14, D15; spec Section 7.5).
- `src/survey_agent/cli.py`: JSON-to-stdout CLI entry point (`verify-run`, `check-version`) with stderr logging and exit codes `0`/`2`/`3`.
- `src/survey_agent/hooks.py`: non-networked license-check and update-check hook stubs (spec Sections 6.6 and 9.5).
- `build.py`: one-command build readiness check recording the exact CPython `MAJOR.MINOR.PATCH` version (spec Section 9.1 / Gate 7).
- `tests/golden/run_record_canonical_vectors.json`: 14 D14 golden canonicalization test vectors.
- Unit and gate tests: `test_canonical_vectors.py`, `test_run_record.py`, `test_errors_and_units.py`, `test_g7_import_graph.py`, `test_d17_leak_guard.py`.
- `.github/workflows/ci.yml`: automated pytest, G7 import-graph check, and D14 canonical vector verification on Python 3.11 and 3.12.
- No runtime third-party dependencies added (core uses Python standard library only; `pytest` is a dev-only dependency).

## Date and Version History

| Version | Date | Author | Summary of Change |
|---|---|---|---|
| v0.2.0 | 2026-12-20 | Charles Rieck / Gemini | Milestone M2 changelog entry. |
| v0.1.0 | 2026-12-20 | Charles Rieck / Gemini | Initial Milestone M1 changelog entry. |

Survey Suite - Personal, non-NOAA | Scheme: #dbadff
