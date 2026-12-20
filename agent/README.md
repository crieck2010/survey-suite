# survey-agent

Canonical source: GitHub repository `crieck2010/survey-agent`.
Version: v0.5.0
Date issued: 2026-12-20
Author: Charles Rieck (with Gemini code scaffold)
Status: pre-commercial development (Milestone M2 record research)
Governing spec: `00_261220_field-to-finish-technical-guidance_v2.0.0.md` (Section 5.1, Section 6.7, Section 7, Section 13)

## Reliance Notice v1, per spec Section 0.5

This repository contains software under development and is not legal advice and not professional surveying advice. It is not a substitute for the official text of any statute, rule, or standard referenced in its documentation. Before any deliverable relies on a cited standard, the licensed surveyor must verify the current official edition and record it in the project manifest, and any conflict between this software or its documentation and an official text resolves in favor of the official text. This software is a tool operated under a licensed surveyor's responsible charge; it makes no professional determinations, and responsibility for every deliverable remains with the licensee who reviews, signs, and seals it. No warranty, express or implied, attaches to this repository or to pre-commercial builds. The MIT license carries its own warranty disclaimer and limitation of liability, and commercial distribution will not begin until director-approved license, disclaimer, and terms-of-use language is in place. Nothing in this repository creates a duty to any third party, and no third party is an intended beneficiary of it. No test, gate, hash chain, checksum, or code-signing certificate is a representation or guarantee of legal compliance, statutory sufficiency, regulatory approval, freedom from defects, or fitness for any particular filing or transaction. Operators remain solely responsible for safeguarding confidential client data (including preventing accidental publication to public repositories) and for verifying whether a jurisdiction mandates specific electronic seal or PKI technologies before delivering any electronic plat.

## Purpose

`survey-agent` is the pure-Python orchestration and audit layer for SurveySuite Field-to-Finish (Decision D2, RULED 2026-12-20). It sequences workflow stages, maintains append-only hash-chained JSONL run records (Decisions D10 and D14), enforces typed fail-closed errors and unit validation (Decision D5), and isolates deterministic engine libraries from UI frameworks (Hard Constraint 7). It computes nothing geometric and holds no authority over verdicts or legal boundary determinations.

## Milestone M1 Scope (v0.1.0)

- Typed fail-closed exception hierarchy and SCREAMING_SNAKE_CASE error/flag code registry (spec Section 5.4).
- Exact-string linear unit validation and conversion: `ift` (0.3048 m exact, default for new projects), `sft` (1200/3937 m exact, legacy only), and `m` (1.0 m exact); rejects bare `"ft"` with `UNIT_TAG_REQUIRED` (Decision D5).
- Append-only, single-writer, hash-chained JSONL run record writer, verifier (`verify-run`), and torn-tail resume handler (Decisions D10, D14, D15; spec Section 7.5).
- Published D14 golden test vectors at `tests/golden/run_record_canonical_vectors.json` (12+ cases).
- JSON-to-stdout CLI entry point (`survey-agent verify-run <path>`, `survey-agent check-version`), with all logging on stderr (spec Section 6.7).
- Non-networked license-check and update-check hook stubs (spec Sections 6.6 and 9.5).
- Tracked `.githooks/pre-commit` public-repo leak guard and `.gitignore` (Decision D17).

## Install

Requires Python 3.11 or newer.

```bash
git clone https://github.com/crieck2010/survey-agent.git
cd survey-agent
python -m pip install -e ".[dev]"
```

## Enable Repo-Side Leak Guard (Required Setup, Decision D17)

Git does not activate tracked hooks automatically on clone. Run this once per clone so staged client job artifacts (`.sproj`, `.sfield.json`, `raw/`, `records/`, `audit/`, `deliverables/`, client PDFs outside `tests/`) are blocked before commit:

```bash
git config core.hooksPath .githooks
```

Verify the hook path:

```bash
git config --get core.hooksPath
```

Note: `tests/` is exempt so gate-test fixtures (such as `tests/gates/g5_no_cloud.sproj`) are allowed.

## One-Command Test

```bash
pytest
```

Gate checks:

```bash
pytest -k test_g7_import_graph
pytest -k test_canonical_vectors
```

## One-Command Example

```bash
survey-agent check-version
```

Verify a completed run record:

```bash
survey-agent verify-run audit/run_<run_id>.jsonl
```

Exit codes: `0` (`PASS`), `2` (`FAIL`, `AUDIT_CHAIN_BROKEN`), `3` (`INCOMPLETE`, torn final line or missing closing event).

## Date and Version History

| Version | Date | Author | Summary of Change |
|---|---|---|---|
| v0.5.0 | 2026-12-20 | Charles Rieck / Gemini | Milestone M2: T1 RecordParse, T2 RecordCompare, D11 control reports, D9 Ollama/llama.cpp ModelProvider adapters, eval harness, and G1/G4/G5 gate tests. |
| v0.1.0 | 2026-12-20 | Charles Rieck / Gemini | Initial Milestone M1 orchestration skeleton, Reliance Notice v1, D17 leak guard, typed errors, D5 units, D10/D14 run records, CLI, and tests. |

Survey Suite - Personal, non-NOAA | Scheme: #dbadff


## M3 Standards Checklists and Self-QC

- NH Lan 500 checklist (`checklists/nh_lan_500_2016_interim.json`) is encoded from the 2016 rule `#12031` and labeled as the 2016 interim baseline per Decision D20. Stamped reliance requires the adopted 2026 text or a recorded `RSA 541-A:14-a, I` holdover determination.
- ALTA/NSPS 2026 checklist (`checklists/alta_nsps_2026.json`) encodes the February 23, 2026 edition.
- Run `PYTHONPATH=src python3 -m survey_agent.cli eval --tasks T3,T4` and `PYTHONPATH=src python3 -m survey_agent.cli checklist --plat <plat.json> --checklist <checklist.json>`.


## M4 Review Package, Approval Binding, and Judgment Queue

- F7 review package assembly refuses `STALE` artifacts (`ARTIFACT_STALE`) and unverified run records (`AUDIT_CHAIN_BROKEN`).
- F8 approval (`audit/f8_approval.json`) uses Decision D13 Option A (`local_os_user_hash_bound`); Option B (`pki_x509_digital_signature`) remains a design placeholder only.
- Gate G2 blocks plat rendering when `adjustment_verdict != VALID` (`ADJUSTMENT_NOT_VALID`).
- Gate G3 rejects non-human queue decisions (`AGENT_DECISION_FORBIDDEN`) and enforces Decision D21 3-field structured rationales (`evidence_relied_on`, `evidence_discounted`, `basis`).
- Gate G6 watermarks drafts with `DRAFT - UNREVIEWED` and refuses unapproved or post-approval tampered seals (`SEAL_WITHOUT_APPROVAL`).


## M5 Legal Research Assist and Watched-Folder Mode

- `T5` LegalResearchAssist renders all candidate authorities under the mandatory `UNVERIFIED RESEARCH LEADS` banner with mechanical `citation_resolves` checks only (zero autonomous cloud egress).
- Optional watched-folder mode (`survey-agent watch --queue-dir <dir> [--enable]`) is OFF by default and stops immediately on any `INVALID` job with `ADJUSTMENT_NOT_VALID`.
- `survey-agent eval --tasks T1,T2,T3,T4,T5,T6` runs all 82 Section 7.7 fixtures.
