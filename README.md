# SurveySuite — field-to-finish land surveying software

[![CI](https://github.com/crieck2010/survey-suite/actions/workflows/ci.yml/badge.svg)](https://github.com/crieck2010/survey-suite/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)

> **Project scope:** this repo is the **terrestrial surveying** half of the
> geospatial suite — field import, least-squares adjustment, drafting,
> drone basemaps, and the desktop app. Remote-sensing work (satellite
> imagery, change detection, site monitoring) lives in its own project:
> **[crieck2010/earthwatch-suite](https://github.com/crieck2010/earthwatch-suite)**.

SurveySuite is a standalone desktop application and computational toolbox that
takes you from the field to a finished plat: import Emlid RTK CSVs, run a user-weighted
least-squares adjustment with a written justification, draft plats/plans/maps
to PDF over a toggleable drone-orthomosaic basemap — all offline, on your
own machine.

**v0.4.0 "figures"** consolidates all 15 terrestrial geomatics engines into a
single, dependency-free monorepo, and adds the native **Figures** toolbox: field-coded
linework from your Emlid shots — a Civil 3D Toolspace-style figure
tree, linework drawn on the map canvas, a QA panel with plain-language
flag explanations, and a strict gate before flagged linework may reach
the plat. Under it: registry-driven **toolbox** architecture,
**Coordinates** CRS-picker toolbox, and **reproject-on-import**.

## The 5-minute field-to-finish tour

1. **Project tab** — New project, name it, pick the CRS in the
   Coordinates toolbox (the field here is read-only — no more freehand
   CRS strings), fill in your surveyor profile once.
2. **Import tab** — pick your Emlid Flow CSVs → Run import. Errors and
   warnings are shown separately; the job saves as `.sfield.json`.
   Geographic exports (lon/lat) can be reprojected into the project
   CRS on import — tick the toggle on the Coordinates tab first.
3. **Adjust tab** — the weights editor shows your stochastic model
   (RTK RMS × scale, mm/√km for levels, arcseconds, mm + ppm). Tune it,
   Validate, then Run adjustment. A green **VALID** banner plus the
   written justification report tells you *why* the adjustment is valid.
   Red **NOT VALID**? Read the report — it names the failed criterion.
4. **Map tab** — zoom/pan your points (colored by FIX/FLOAT/SINGLE),
   toggle the drone basemap on/off, slide the opacity.
   4b. **Figures tab** — build linework from your coded shots
   (`EC1 *bl` ... `EC1 *el`): figure tree on the left (click to zoom),
   linework on the canvas, QA panel at the bottom explaining every
   flag in plain language. Strict mode refuses flagged linework from
   the plat — no override.
5. **Basemap tab** — load your DJI Terra / ODM GeoTIFF, check the
   GSD-vs-scale verdict, build overviews once, attach to the project.
6. **Draft tab** — order your boundary points, pick sheet + scale,
   Compose PDF. The plat carries the title block with seal/signature
   block, line/curve tables, and your adjustment report as an appendix.
   If the adjustment isn't VALID, there is no plat — no override, on purpose.
7. **Coordinates tab** — search the 345-entry CRS registry ("york long
   island", or EPSG `6539`), filter by type/state, or get suggestions
   for a lat/lon; **Set as project CRS** writes it into the `.sproj`.
   The datum note is editable and copies straight into the Draft tab.

## Install (from source)

```bash
git clone https://github.com/crieck2010/survey-suite.git
cd survey-suite
pip install -e .                 # zero external dependencies!
survey-suite                     # launch the desktop app
```

Requires Python ≥ 3.9 (3.11/3.12 recommended). Pure Python + tkinter —
no compiled dependencies, works fully offline after install.

## Build the Windows .exe (on your ASUS)

PyInstaller builds for the OS it runs on, so the distributable `.exe`
must be produced on a Windows PC. On the ASUS:

1. Install **Python 3.11 or 3.12** from python.org (check "Add python.exe
   to PATH").
2. Double-click **`build_exe.bat`** — installs everything, builds
   `dist\SurveySuite\SurveySuite.exe`.
3. (Optional installer) Open **`installer.iss`** in Inno Setup and hit
   Compile → `SurveySuite-0.3.0-setup.exe`.

That's it — three steps, no command line needed after step 1.

## The engines

| Package | What it does |
|---|---|
| `survey-cogo` | COGO: inverses, forwards, intersections, traverses, areas |
| `survey-levels` | Differential leveling: HI reduction, page checks, misclosure |
| `survey-adjust` | Least-squares: level nets, angle adjustment, chi-square testing |
| `survey-geodesy` | Ellipsoids, ECEF, Helmert, Transverse Mercator, UTM, Vincenty |
| `survey-raster` | Rasters: indices (NDVI/EVI/...), stats, resampling, tiling |
| `survey-pointcloud` | Point clouds: thinning, ground classification, DEMs, volumes |
| `survey-gnss` | GNSS: NMEA parsing, WGS84, DOP, session statistics |
| `survey-field` | Field import: Emlid Flow/ReachView CSV -> canonical job, validation, optional `--target-crs` reprojection |
| `survey-adjust-workflow` | Adjustment: user-weighted LS (RTK means, level nets, traverse), Baarda snooping, justification reports |
| `survey-drafting` | Drafting: plats/plans/maps to PDF, validity gate, metes-and-bounds |
| `survey-basemap` | Drone basemap: GeoTIFF reader, overviews, CRS gate, drafting adapter |
| `survey-crs` | CRS registry + transforms: 345 EPSG-researched entries (NAD83(2011) SPCS, WGS 84 UTM, geographic), stdlib TM/LCC/Hotine/UTM engine, datum accuracy metadata, picker API, CLI |
| `survey-linework` | Field coding / linework: Emlid-convention code sets, description keys, figure builder (arcs, offsets, closure), figures interchange, drafting/cogo adapters |

Each engine is pure Python, dependency-free, independently tested, and
usable on its own. This repo adds the product layer:

- **`suite.project`** — the `.sproj` project manifest (portable, relative paths)
- **`suite.runners`** — field-to-finish orchestration, Tk-free and tested
- **`suite.app`** — the tkinter desktop app (thin UI over the runners)
- **`suite.workflows`** — cross-engine integration workflows
- **`suite.licensing` / `suite.updates`** — monetization hooks (stubbed, fail-open)
- **`build.py`, `build_exe.bat`, `installer.iss`** — Windows packaging


## The agent layer

- **`agent/`** — survey-agent v0.5.0, the agentic field-to-finish
  orchestration layer, moved into this repo on 2026-12-20 under director
  ruling D22. It was built the same day as the standalone repo
  crieck2010/survey-agent (milestones M1-M5 under governing spec v2.0.0),
  which remains the archive of record for its milestone history; the
  imported tree is byte-identical to that repo's v0.5.0 release state.
  The agent sequences ingest, record research, standards checklists and
  QC, the review package with approval binding and the PLS judgment
  queue, legal research assist, and watched-folder mode, and enforces
  the seven hard-constraint gates from the spec. Pure Python, UI-free by
  enforced rule (gate G7), with its own test suite (52 tests) running as
  a separate CI job. Its own README inside `agent/` carries Reliance
  Notice v1.

  **Wiring status (2026-12-21):** the F1-F6 subprocess wiring that
  connects the agent layer to the engines is specified in wiring spec
  v0.3.0 (approved). W1 (wiring prerequisites) is merged to master
  (PR #2). W2 (agent run, F1-F4), W3 (F5-F6 verdict), and the P311
  Python 3.11 compatibility fix are verified and pushed on their
  feature branches, held for the owner's merge review. The next step
  is the end-to-end demo on the packaged Windows build. The Windows
  packaging does not include the agent layer yet.

  **Design rule:** the agent never resolves boundary discrepancies and
  never overrides the validity gate. It assembles the review package;
  a licensed surveyor reviews it and stamps.

## FAQ

**Where does the .exe come from?**
From *your* machine. `build_exe.bat` runs PyInstaller locally and bundles
the Python interpreter plus all thirteen engines into one file. Nothing is
downloaded at runtime; the app works fully offline.

**Do I need internet?**
Only for the initial `pip install` (engines come from GitHub). After that,
field -> plat runs offline.

**Why won't it draft my plat?**
The validity gate: drafting requires a VALID adjustment verdict. Open the
justification report on the Adjust tab — it names the failed criterion
(datum, redundancy, stochastic model, or unresolved blunders). Fix the
cause, re-run, then draft. There is deliberately no override.

**Can I use it for licensed plats?**
The plat title block carries a seal/signature block from day one. In NY
(and most states) a plat needs a licensed PLS seal to be recorded — the
software prepares everything up to the seal; the license is yours to earn.

**Is my data sent anywhere?**
No. Everything runs locally. The update check fetches one tiny version
file and never sends anything.

**Does it process raw GNSS baselines?**
No — Emlid Flow/Studio does your baseline processing; SurveySuite imports
the processed solutions. Raw carrier-phase processing is out of scope.

## Docs

- [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) — every toolbox, and the
  weights editor explained (doubles as FS-exam study material)
- [`docs/TOOLBOXES.md`](docs/TOOLBOXES.md) — the toolbox registry
  contract: how to add a new toolbox without touching the app
- [`docs/INTEROP.md`](docs/INTEROP.md) — the contracts between this repo
  and the engine repos
- [`CHANGELOG.md`](CHANGELOG.md) — version history
