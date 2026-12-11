# Decision memo after the five-task engineering rehearsal

For Anik and Kiko, 10 December 2026. The protocol asks five questions before any larger cohort. The answers below use the sealed run `runs/eng-five-task`, which has 20 trials on 5 tasks from 1 repository with zero-inference workers. Every answer is descriptive. Support is too thin for a claim about any policy.

| Review question | Answer from this run | Support |
|---|---|---|
| Did completed workflows leave recoverable errors? | Yes. 8 of 20 final candidates were wrong. Guided repair or the front-loaded control fixed up to 4 of them. The other 4 were unreachable for every arm. | 2 tasks |
| Did blind, guided and restart have discordant successes? | Guided beat blind on 3 trials and never lost. Restart never succeeded where the workflow failed. | 8 initially wrong trials, 2 tasks |
| Did a diagnostic distinguish a valuable action? | No. With blind repair it changed 4 actions and no outcome, for a mean difference of -0.09 against the executable failure rule. | 20 trials |
| Did it help a matched repair? | Yes. informed_guided minus informed_blind was +29.59, with 3 better, 1 worse (a paid repair that failed) and 4 tied. | 8 changed trials |
| Were gains larger than diagnostic and repair expense? | Here yes, because the diagnostic costs two candidate evaluations. That price says nothing about a hosted diagnostic. | Not transferable |
| Did a stronger initial budget or fixed review solve the same cases more cheaply? | A larger search budget solved none of them. Showing the solver the diagnostic's permitted cases from the start solved 4 of 8, one more than the informed policy, at 4.06 units against 5.13. | 20 trials |

## What the rehearsal settles

The instrument works on real code. Patches are sealed before grading, workers cannot read grading inputs or each other, blind and guided repair differ in one field, restoration is exact and repeatable, every path respects its budget, and the analysis runs on the export without change.

## What it does not settle

Whether any of this holds for a language model on real issues. The search workers cannot second-guess a candidate without a failing case, so blind repair cannot damage a correct answer here. A model can. The diagnostic here only runs existing cases, so a control that runs those cases first dominates it. A model diagnostic could write new tests or point at a requirement, which that control cannot copy.

## Costs measured

Collecting all six branches for 20 trials used 283.35 work units, 168 CPU seconds and 181 wall seconds on a two-CPU container, with zero calls and zero dollars. A hosted five-task collection has seven model workflows per trial and its cost is unknown until one task is measured. The [authorization request](AUTHORIZATION_REQUEST.md) lists what has to be decided first.

## Recommendation

1. Do not expand to 40 to 60 tasks yet. The stopping rule in the protocol applies, since the only measured gain was matched by a simpler control.
2. Add the front-loaded evidence control to the contract as a seventh action before any hosted collection. Without it the feedback contrast overstates what a diagnostic buys.
3. Decide whether to run the frozen mechanical protocol once on the 26 reserve tasks. It costs nothing, takes about 20 minutes of wall time for four draws each, and would be the first run on tasks that no setting has seen. It still describes a search procedure and a single repository.
4. For the hosted pilot, first measure one SWE-bench-Live task on a native x86-64 Linux host with Docker, with a written cap, then revisit this memo with real costs.
