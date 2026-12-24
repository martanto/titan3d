# Plan: a slimmer README and a clearer wiki

Written 24 December 2026. Status: **done.** Branch: `dev/wiki-technical-docs` (PR #1).

## Overview

The README has 779 lines. It is a landing page, a user guide, a parameter reference and a verification report in one,
and it repeats parts of the wiki. The same fact then has to be corrected in two places.

The wiki is the single source of truth. The README becomes a short landing page of about 200 lines, and each detail
moves to one wiki page. Where the wiki already covers a subject, the README text is compared with it, missing facts are
merged, and the rest is deleted. Every wiki page is then edited for clear, concise prose.

| README section | Lines | Destination |
|---|---:|---|
| Contents | 30 | Shorter list |
| Introduction, screenshots | 60 | Stay, shorter |
| Requirements | 12 | Stay |
| Installation | 102 | Quick install and "from source" stay; the rest to new `Installation.md` |
| Files to prepare | 24 | New `User-Guide.md` |
| Running titan3d | 22 | Start command stays; the rest to `Installation.md` |
| Deploying behind nginx | 36 | `deploy/README.md` |
| Using the web app | 119 | `User-Guide.md` |
| Parameters | 118 | `API-Reference.md` (fields, already there), `Titan2D.md` (guidance, engines) |
| Outputs | 26 | `User-Guide.md` |
| Command line | 24 | `CLI-Reference.md`, already there |
| HTTP API | 22 | `API-Reference.md`, already there |
| Model and numerics | 27 | `Titan2D.md` |
| Verification | 54 | New `Verification.md`; a short summary stays |
| Troubleshooting | 24 | New `Troubleshooting.md` |
| Repository layout | 17 | `Architecture.md` |
| Development | 19 | Stays |
| Roadmap | 29 | New `Roadmap.md` |
| References | 11 | `Titan2D.md`; the Titan2D and DEMNAS credits stay |

## Goals

- The README has at most 220 lines. A new reader can see what titan3d is, install it, start it and find the rest.
- No fact is lost: everything removed is in the wiki or in `deploy/README.md`.
- Each subject has one home. The README links to it and does not repeat it.
- Every relative link and anchor works.
- Wiki pages use plain, active sentences. Editing changes no number, unit, field name, command or conclusion.
- CI runs only for pull requests to `main`.
- The statement that results are not official hazard maps stays in the README.

## Tasks

### 1. Installation page

Create `wiki/Installation.md`: installed copy, from source, updating, API only, settings, and the original Titan2D engine
with Docker. Keep the heading "Install the original Titan2D engine (optional)" so its anchor stays the same. Shorten
"Install" in Home to a link.

### 2. User guide

Create `wiki/User-Guide.md`: preparing a DEM and a scenario file, Setup, Run, Results, Runs, presenter mode, examples,
System and outputs. Move the first simulation from Home here. Merge the artifact table with "Run artifacts" in
`Backend.md`, so that only one table remains.

### 3. Parameters and model

Compare the README tables with "Scenario fields" in `API-Reference.md`, field by field. Move calibration guidance and the
descriptions of both engines to `Titan2D.md`. Do not create a separate parameters page: tests check the API Reference
against the code, and a second table would not be checked.

### 4. Verification page

Create `wiki/Verification.md`: the Colima results table, the test table and how to run the suite. Merge it with
"Verification cases" in `Titan2D.md`. Update the test totals from CI.

### 5. Troubleshooting and roadmap pages

Create `wiki/Troubleshooting.md` with the table, and move the FAQ from Home into it. Create `wiki/Roadmap.md` with the
status table; it links to the five `Roadmap-*` pages.

### 6. Deployment and layout

Move the nginx section to `deploy/README.md` and the repository layout to `Architecture.md`.

### 7. Rewrite the README

Write the short README from what is left. Update the links to README sections in `deploy/README.md`, `API-Reference.md`,
`Architecture.md`, `Backend.md`, `CLI-Reference.md`, `Colima-Example.md`, `Frontend.md`, `Home.md` and
`Titan2D-Native-Engine.md`. In `backend/README.md`, the PyPI page, point "User guide" to `User-Guide.md`.

### 8. Rename the older plan

Rename `Titan2D-Parameter-Plan.md` to `PLAN-Titan2D-Parameters.md` and update its links, including `AGENTS.md`. Both plans later moved
from `wiki/` to `plan/`.

### 9. Edit the wiki

Edit every wiki page with the *writing-clearly-and-concisely* skill: active voice, positive statements, concrete words, no
needless words. Correct facts that are out of date. Dated results in reports stay as they were measured.

### 10. CI trigger

Run `.github/workflows/ci.yml` only for pull requests to `main`, and say so in `Releasing.md`.

### 11. Final check

List the new pages in Home and the sidebar. Check all relative links and anchors, compare the old README with the new
pages section by section, and run the documentation tests.

## Progress tracker

Each finished task is one commit, which also ticks its box here.

- [x] 1. Installation page
- [x] 2. User guide
- [x] 3. Parameters and model
- [x] 4. Verification page
- [x] 5. Troubleshooting and roadmap pages
- [x] 6. Deployment and layout
- [x] 7. Rewrite the README
- [x] 8. Rename the older plan
- [x] 9. Edit the wiki
- [x] 10. CI trigger
- [x] 11. Final check

## Follow-ups

Outside this plan:

- Add the link and anchor check to the test suite, so that CI finds broken documentation links.
- `Roadmap-2-Two-Phase.md` ends with a checkpoint log that repeats `Pitman-Le-Interface-Audit.md`. Decide whether to keep both.
- Several two-phase and AMR reports give commands for scripts that were removed with the old solver. They say so now; the
  commands could go.
- The comment in `backend/scripts/colima_example/colima.yaml` names an old document path. Correct it with the next
  release of the Colima example, because the current one has a pinned SHA-256.
- Drop `docs/` when the Signals handover is finished. `backend/tests/test_api_docs.py` also reads that folder.
- The PyPI page of version 1.0.0 cannot change; its links must keep working until the next release.
