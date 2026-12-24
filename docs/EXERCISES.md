# Exercises

Do these yourself, without an assistant writing the code. Each one ends with something to explain aloud. There are no solutions here on purpose.

Use the dev split while you work. Run the test split once at the end; `eval/results/test_runs.jsonl` records each use.

## Warm-up

**1. Trace one question.** Run `agentops ask "How many noise complaints were there in Queens?" --trace`. Draw the path through the graph from memory, then compare it with `graph.py`.
*Done when* you can say what each node added to the state and why there were two or more drafts.

**2. Break the guard on paper.** Write 10 queries you think might get past `sqlguard.py`, then add them to `test_sqlguard.py`.
*Done when* each has a test, and you can explain which layer would stop it if the guard didn't.

**3. Add a table.** Add a 13th synthetic table to `catalog.py` and `fixtures.py`, update the manifest and write 5 labelled questions.
*Done when* tests pass and you can explain which files needed no change, and why.

## Core

**4. Semantic embeddings.** Implement another embedder with the same `embed` method, using a small local model. Compare retrieval alone and the whole workflow.
*Done when* you have recall at 4 for both embedders, a before and after accuracy, and a reason for the difference, even if it's zero.

**5. Fewer silent errors.** Ten of 100 held-out answers are wrong with no caveat. Design a check that warns more often without flagging many correct answers.
*Done when* you report both rates on dev: wrong answers flagged and right answers flagged.

**6. Cost limit.** Use `EXPLAIN (FORMAT JSON)` to reject queries above a planner cost before running them.
*Done when* a test shows a costly join rejected in milliseconds, and you can say when planner estimates mislead.

**7. Shared cache.** Put a Redis version behind the `ToolCache` interface.
*Done when* two server processes share hits, a Redis outage only makes things slower, and you can explain what single-flight now requires.

## Stretch

**8. Run a real model.** Use a local or paid model with your own account. Set a spending limit first.
*Done when* you have accuracy with an interval, real token counts, and an error analysis of 10 failures.

**9. Review the labels.** Check 30 gold queries by hand against `LABELING.md`.
*Done when* you know your disagreement rate and how it affects the reported accuracy.

**10. Learned critic.** Test whether an LLM review adds anything beyond the rule-based checks.
*Done when* you have an ablation and a recommendation that includes cost.
