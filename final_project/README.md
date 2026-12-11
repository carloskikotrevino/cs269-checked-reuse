# Final project code, data and results

This folder holds the code, data and results for the CS 269 final project by Kiko and Anik on verification, recovery and final-candidate diagnosis in agentic workflows.

The project asks what a diagnostic changes after a workflow has already chosen its final answer. It can change what the controller does next, or it can change what the repair worker is told. The paired design here measures those two effects separately.

## What is here

| Path | Contents |
|---|---|
| `src/paired/` | Record model, nine fixed policies, harness and analysis for the paired design |
| `scripts/`, `tests/` | Demo, validation, analysis and math checks, with their tests |
| `configs/`, `examples/`, `datasets/` | Schema, pilot plan, synthetic fixture and the invoice dataset |
| `results/`, `figures/` | Saved results from the earlier studies and from the synthetic fixture |
| `theory/` | Scripts and saved outputs that check the math numerically |
| `experiments/benchmark/` | Pinned sources and task selection for the planned SWE-bench-Live pilot |
| `historical/` | Code from the earlier phases, including a frozen copy of this repo's `kiko_component` and `reference` |
| `manifest/` | Checksums for the full project package |
| `pilot_v1/` | Real execution backend and a zero-spend rehearsal on QuixBugs, with sealed runs, analysis and reports |

## Run it

Use Python 3.11 or later. The commands below need no third-party packages. The pilot tests also need Linux with bubblewrap, and the ones that use the sandbox skip without it.

~~~sh
cd final_project
python3 -B -m unittest discover -s tests
python3 scripts/demo.py --out /tmp/paired-demo
python3 scripts/validate.py --data /tmp/paired-demo
python3 scripts/analyze.py --data /tmp/paired-demo --out /tmp/paired-demo-analysis
python3 scripts/check_math.py
python3 -B -m unittest discover -s pilot_v1/tests
python3 pilot_v1/scripts/analyze_pilot.py --data pilot_v1/runs/eng-five-task --out /tmp/pilot-rescore
~~~

The last command scores the sealed five-task run again. Its output matches `pilot_v1/runs/eng-five-task-analysis` file for file. See `pilot_v1/README.md` for the full collection and grading steps.

## How to read the results

Nothing in `pilot_v1` called a model or spent money. Its workers are deterministic search programs, so the rehearsal tests the machinery and says nothing about how LLM agents behave. The fixture under `examples/synthetic` is authored test data. The planned SWE-bench-Live pilot has not been run, and no real issue, patch or image from it is in this repo.

## What is not here

The written material is kept out of this public repo. That covers the project notes, the PDFs, the theory write-ups and the final report.

A few things depend on those files.

- `scripts/verify_package.py` and `scripts/replay_findings.py` check hashes for the whole package, so they stop at the first missing file here.
- `pilot_v1/MANIFEST_SHA256.tsv` lists six files outside `pilot_v1` that are not published.
- Some README files link to notes that are not in the repo.

Two optional test suites need extra packages. `historical/strands/tests` needs the Strands SDK pinned in `historical/strands/requirements.txt`. `theory/relative/test_relative.py` needs numpy and scipy.

## Data credits

- QuixBugs by James Koppel, MIT license, commit `4257f44b0ff1181dedaedee6a447e133219fcebf`. The bundles under `pilot_v1/custody` contain program text and test cases from that repository. The license text is in `THIRD_PARTY_LICENSES/QuixBugs-LICENSE.txt`.
- LiveCodeBench official submissions at revision `6ca212e9c2039373f6e5069d37ffa9db66e23736` and its task dataset at revision `0fe84c3912ea0c4d4a78037083943e8f0c4dd505`.
- GVS5H run archive at revision `40ec3d29a809e0c0a64a4f360fae3085d8f2464f`, credited to its authors, Persis Capital, under CC BY 4.0.
- BigCode HumanEvalPack at revision `9a41762f73a8cb23bb5811b73d5aab164efcf378`.

The archived solver results under `results/` are summaries computed from those public archives. Their original task texts, private tests and candidate programs are not included. `datasets/archive_sources.json` lists the exact public files with sizes and digests.
