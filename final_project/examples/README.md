# Synthetic checkout and grading fixture

`synthetic/` is a completed run of the authored integer-rule fixture. Twelve example tasks in four artificial repositories each have two draws. Every trial has six branch receipts, including a separate larger-initial-budget comparator. These examples exercise data handling and accounting. The pass rates are chosen consequences of the fixture.

The public issue asks for an integer's magnitude or twice its magnitude. A complete candidate is a three-case rule table in `artifacts/candidates/`. The original workflow checks a permitted positive example and escalates after disagreement. Each trial stores the actual final answer of that workflow. The independent diagnostic checks a different permitted example. Blind workers finish before any diagnostic acquisition. Each repair worker starts in a clean directory in isolated-mode Python with a scrubbed environment. Its only domain data are delivered via stdin. The two bounded repairs receive the same model, tools, seed and checkpoint. Guided repair additionally receives the diagnostic output. The evaluator runs the resulting rule tables on five private fixture inputs. Two repairs can independently reach identical candidate hashes.

The fixtures contain an unnecessary intervention that can damage a correct answer, an error outside a diagnostic's coverage, a repairable failure, exhausted path budgets and authored operational failures. A grader outage on a completed candidate illustrates why a missing correctness label must stay missing.

From the handoff root, rebuild and validate with:

~~~sh
python3 scripts/demo.py --out runs/regenerated
python3 scripts/validate.py --data runs/regenerated
~~~

Run the demo in a new or empty destination. Model-call and token counts are zero, computed provider spending is zero and provider usage is null. The mock solver-run count and synthetic tariff units have their own fields. Solver, verification and restoration units sum to the total fee. Repeated work is reported inside that total. Time fields in this copy are actual local measurements. Repeating the command preserves task IDs, checkpoints, candidates, statuses and grades. A new run measures new timings and therefore has its own public collection seal.

The four analysis tables are `trials.jsonl`, `diagnostics.jsonl`, `branches.jsonl` and `private/grades.jsonl`. The first three are sealed before grading. `collection_metadata.json` records collection timings and end-to-end wall time through the grading subprocess. Elapsed time excludes the final integrity validation and atomic publication. The six-branch collection pays for more work than a single deployed policy selecting a branch. See [data contract](../ANIK_KIKO_INTERFACE.md).
