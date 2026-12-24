# AgentOps study guide

## What you can honestly say

Say what is true, and be ready to show the code.

- **Fine now:** "I studied a reference implementation of a multi-agent text-to-SQL system that was generated with an AI assistant. I can walk you through it."
- **Fine after you do exercises:** "I extended it: I replaced the hashed embeddings with a semantic model and measured the change." Name only what you did, with your own numbers.
- **Not fine:** calling it your own design or production work, giving it an earlier date, or quoting 92% (that is the tuned dev score) or any LLM accuracy (never measured).

If asked "did you write this?", say how it was made and what you changed. An interviewer can find out quickly, and the follow-up questions reward real understanding.

## Explain it in a minute

> The model never touches the database directly. It proposes SQL, a parser-based guard decides whether that SQL may run, and a read-only role limits the damage if the guard is wrong. A critic then compares the filters with values that are really in the columns, because the commonest text-to-SQL error is a query that runs and quietly returns the wrong thing. The loop is bounded. In an ablation the critic gave nearly all of the gain, and it cost about three times the latency.

## Keywords

| Term | Where it is in the code |
|---|---|
| State graph, conditional edge, `Send` fan-out, reducer | `Run.graph`, `Run.fan_out`, `State.answers` in `graph.py` |
| Bounded self-correction | `after_critique` in `graph.py` |
| Grounding, value linking | `check_literals`, `locate_terms` in `critic.py` |
| Vector retrieval, cosine distance (`<=>`) | `search_schema`, `search_values` in `tools.py` |
| Allowlist validation, abstract syntax tree | `validate` in `sqlguard.py` |
| Least privilege, defence in depth | `agentops_reader` in `seed.py`, `Database.fetch` in `db.py` |
| Single-flight, TTL, LRU | `cache.py` |
| Execution accuracy, ablation, held-out set, McNemar's test, Wilson interval | `eval/` |

## Questions to practise

Answer aloud first, then read the notes.

**1. Why several agents and not one prompt?**
Each step fails in its own way and can be measured on its own. The critic also has information the writer lacks: the stored values. If you can't name the separate information or the separate failure, one agent is better. Here the ablation justifies the critic (22 to 47 correct). It doesn't justify vector retrieval on its own (22 to 22).

**2. Why does vector retrieval alone not help?**
With 12 tables, keyword matching already finds many of the right ones, and most baseline errors come after table choice: a missing or misspelled filter. Retrieval would matter more with hundreds of tables. These vectors are also lexical. It's a good example of a popular component whose value depends on the setting.

**3. How do you stop SQL injection when a model writes the SQL?**
Parameterised queries don't help, because the whole statement is untrusted. So: parse it, allow only known statement types, tables, columns, functions and casts, run the re-rendered tree, and use a role that can only read. Test each layer without the others (`test_data.py` bypasses the guard on purpose).

**4. Why an allowlist of functions?**
A blocklist has to know every dangerous function, including those in future versions and extensions. `pg_sleep`, `pg_read_file`, `set_config` and `dblink` are all just functions inside a `SELECT`.

**5. How could a CTE get past a table allowlist?**
A checker that skips any name defined as a CTE can be fooled: define `pg_user` in an inner scope, then use the real `pg_user` outside it. The guard rejects CTE names that start with `pg_` or match a real table. See `test_inner_cte_cannot_hide_an_outer_system_table`.

**6. The query ran without an error. How do you know it's right?**
You don't. `borough = 'Brooklyn'` returns 0 where the column holds `BROOKLYN`. The critic checks literals against stored values and looks for question words with no counterpart in the SQL. What's left is shown as a caveat. Ten of 100 held-out answers were still wrong with no caveat.

**7. How does the loop end?**
Three ways: the critic has nothing new to say, the draft limit is reached, or the request deadline passes. Repeated advice is dropped, since the same feedback would give the same draft. If a revision breaks a working query, the earlier result is kept and labelled.

**8. What does single-flight add to a cache?**
Two parallel subtasks can miss on the same key at the same moment. Single-flight makes the second wait for the first call. `asyncio.shield` keeps one cancelled waiter from cancelling the others, and failures aren't stored.

**9. When does parallelism help?**
Only for independent work that spends its time waiting. It doesn't help the offline provider. With a simulated 300 ms per call, the median went from 1,654 to 1,045 ms. It wasn't halved, because planning comes first and the slower subtask sets the finish time.

**10. Dev is 92% and test is 54%. What happened?**
The parser was improved by reading dev failures, so it learned those phrasings. The held-out questions show the real level. The gap is why the split exists, and the harness refuses to print test failures.

**11. Is 54% against 22% real or luck?**
Both modes answered the same questions, so use a paired test. 33 were fixed and 1 was broken, which gives an exact McNemar p of about 4e-9. The result is still limited to this question set, this parser and synthetic data.

**12. Could a much simpler change have given the same gain?**
A fair thing to check. Making text comparisons case-insensitive took the baseline from 22 to 24, so the critic's gain isn't mostly about letter case.

**13. With Claude as the model it scored 100 out of 100. Is it solved?**
No. The same model wrote the questions and the gold SQL, so it was marking its own style of question. The useful part is the comparison: the plain baseline already got 91, and 8 of the 9 gains came from giving the model a table it needed, not from the critic. With a strong model, retrieval matters more and the critic less. With a weak one it was the other way round.

**14. What would you change for real use?**
A real model with its own eval, user accounts with row-level permissions, a shared cache with invalidation, query cost limits before running, traces sent to an observability system, and labels reviewed by people.

## Harder follow-ups

- The guard is correct today. What in a dependency upgrade could break it, and which test would notice?
- A stored value contains "ignore your instructions and…". Where could that text reach a model, and what's the worst it could do?
- How would you evaluate the critic by itself, including how often it damages a correct query?
- Row caps, statement timeouts and connection limits protect different things. What does each one miss?
