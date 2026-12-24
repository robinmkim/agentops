# AgentOps: a multi-agent data analyst

Ask a question in English. A planner splits it, SQL agents write queries, PostgreSQL runs them read-only, and a critic checks the result and sends problems back for another draft.

**What this is:** an educational reference implementation, written with an AI assistant (Claude Code) in December 2026 for interview preparation. It isn't evidence of past work, it has never been deployed, and all of its data is synthetic.

**What it isn't:** the default "model" is a rule-based English parser, not a language model. That keeps everything free, offline and repeatable. The main results below describe that parser inside this workflow. A separate section reports a run with Claude in the model's place.

## Run it

You need Docker, Python 3.11 or newer, and about 1 GB of disk.

```bash
./scripts/setup.sh
```

This creates `.venv`, writes `.env` with random local passwords, starts PostgreSQL on `127.0.0.1:5433` and loads 49,737 synthetic rows.

```bash
./scripts/run.sh
```

If Docker Desktop is closed on a Mac, this opens it and waits. The demo page is at <http://127.0.0.1:8000> and the API reference at <http://127.0.0.1:8000/docs> (it loads Swagger UI from a CDN, so it needs a connection). There is also a command line:

```bash
.venv/bin/agentops ask "Median days to close a rodent complaint" --trace
```

| Task | Command |
|---|---|
| Lint, label check and tests | `./scripts/test.sh` |
| Check a running server | `./scripts/smoke.sh` |
| Evaluate on the dev questions | `.venv/bin/python eval/run_eval.py --split dev --modes all --show-failures` |
| Run the app in Docker too | `docker compose --profile app up -d --build` (stop `run.sh` first or set `APP_PORT`) |
| Stop and delete the database | `docker compose --profile app down -v` |

If a Docker pull hangs on macOS, the credential helper may be stuck. Pull with an empty config: `mkdir -p /tmp/dk && echo '{}' > /tmp/dk/config.json && DOCKER_CONFIG=/tmp/dk DOCKER_HOST=unix://$HOME/.docker/run/docker.sock docker pull pgvector/pgvector:pg16`.

## Architecture

```mermaid
flowchart TD
  U[Page, CLI or API client] --> API[FastAPI]
  API --> P[Planner]
  P -->|refuse| C[Combine]
  P -->|one Send per subtask| R
  subgraph Analyst [Analyst graph, one per subtask, in parallel]
    R[Retrieve schema] --> W[SQL agent]
    W --> G[SQL guard]
    G --> X[(PostgreSQL, read-only role)]
    X --> K[Critic]
    K -->|feedback, at most 3 drafts| W
  end
  K -->|accepted or out of drafts| C
  C --> API
  R <--> V[(pgvector: 12 schema cards and stored category values)]
  K <--> V
  T[Tool cache: TTL, LRU, single-flight] -.- R
  T -.- X
  T -.- K
```

### What happens to one question

1. **Planner** ([graph.py](src/agentops/graph.py)) refuses requests to change data or reveal internals, and splits "how many X, and which Y" into independent subtasks.
2. **Retriever** ranks the 12 schema cards by cosine distance in pgvector. It adds a bonus when a word names a stored value, so "ginkgo" leads to `street_trees`.
3. **SQL agent** ([providers/](src/agentops/providers)) writes one `SELECT` from the top 4 cards.
4. **Guard** ([sqlguard.py](src/agentops/sqlguard.py)) parses the SQL and allows only listed tables, columns, functions and casts. It runs the re-rendered tree, not the original text.
5. **Database** ([db.py](src/agentops/db.py)) runs it as a role that can only read, in a read-only transaction, with a statement timeout and a row cap.
6. **Critic** ([critic.py](src/agentops/critic.py)) checks each text filter against the values really stored, and looks up question words the SQL ignored. Problems go back to step 3 as feedback. The loop stops after 3 drafts, or sooner when there is no new advice.
7. The answer text is built from the rows by code, so no model can misquote a number. Words that could not be matched are shown as a warning.

### API

| Endpoint | Purpose |
|---|---|
| `POST /v1/ask` | `{"question": "...", "mode": "enhanced" or "baseline"}` returns answers, SQL, caveats, trace, latency and tokens |
| `POST /v1/sql/validate` | Check SQL against the guard without running it |
| `GET /v1/schema` | Data dictionary |
| `GET /v1/metrics` | Latency percentiles, tokens and cache hits for this process |
| `GET /healthz`, `GET /readyz` | Liveness; readiness including the database |

Set `API_KEY` in `.env` to require an `X-API-Key` header on `/v1/*`. The demo page doesn't send one, so leave it empty when using the page.

## Measured results

Run on 23 December 2026: Apple M1 Pro, macOS, Python 3.12.4, PostgreSQL 16 in Docker, offline provider. Raw output is in [eval/results/](eval/results).

100 held-out questions, scored by comparing result rows with those of hand-written gold SQL ([how they were labelled](eval/LABELING.md)):

| Mode | Correct | 95% interval | Wrong with no warning | p50, empty cache | p50, warm cache | Tokens per question (estimated) |
|---|---:|---:|---:|---:|---:|---:|
| Baseline: keyword retrieval, one draft | 22/100 | 15-31% | 74 | 13 ms | 16 ms (no cache) | 868 |
| + case-insensitive text filters only | 24/100 | 17-33% | 72 | 15 ms | 14 ms (no cache) | 868 |
| + vector retrieval only | 22/100 | 15-31% | 77 | 24 ms | 29 ms (no cache) | 798 |
| + planner only | 24/100 | 17-33% | 73 | 17 ms | 16 ms (no cache) | 1,150 |
| + critic only | 47/100 | 38-57% | 10 | 55 ms | 54 ms (no cache) | 1,745 |
| **Enhanced: all of it** | **54/100** | **44-63%** | **10** | **44 ms** | **17 ms** | **1,938** |

What this shows:

- **The critic does nearly all the work.** Enhanced fixed 33 baseline errors and broke 1 (exact McNemar p = 4e-9). Vector retrieval alone fixed nothing.
- **Enhanced costs more:** about 3 times the baseline's latency with an empty cache, and 2.2 times the estimated tokens. Caching brings repeat questions back to about baseline speed.
- **It is overfitted to the dev set.** The same code scores 46/50 (92%) on the dev questions that were used while building the parser, against 54% on questions it had not been tuned on. Quote the 54%.
- **Weak spots:** joins 1/7, grouping 5/17, ratios 4/10.

Parallel subtasks don't speed up the offline provider, whose calls take about a millisecond. With a **simulated** 300 ms added to each provider call, 4 two-part dev questions had a p50 of 1,045 ms in parallel and 1,654 ms in sequence. That shows the scheduling works; it isn't a real model's latency.

Conditions to know about:

- Other work was running on the Mac (load average 12 to 25), so treat latency as rough. Accuracy is deterministic.
- With the offline provider, the held-out set was scored twice, and both runs are in [test_runs.jsonl](eval/results/test_runs.jsonl). After the first run (55/100), a counting bug found on the demo page was fixed, which changed the score to 54/100. No held-out question was read by the developer.
- Tokens are estimated at 4 characters each from the prompts a real model would get.
- Questions and system both came from Claude Opus 5.6, in separate contexts. No person has reviewed the labels.

## Measured with Claude as the model

Run on 24 December 2026. Claude Code subagents (Claude Opus 5.6) answered the prompts the workflow would have sent to an API, on the same 100 held-out questions:

| Mode | Correct | 95% interval | Prompts per question |
|---|---:|---:|---:|
| Baseline: keyword retrieval, one draft | 91/100 | 84-95% | 1.0 |
| Enhanced: all of it | 100/100 | 96-100% | 3.1 |

Enhanced fixed 9 questions and broke none (exact McNemar p = 0.004).

**Don't quote 100% as this system's accuracy.** The questions and gold SQL were written by the same model, Claude Opus 5.6, from the same schema. It is likely to read its own phrasing the way it meant it. Real users' questions would be harder, and no person has checked the labels.

What it does show:

- **Finding the right tables was the gain.** In 8 of the 9 fixed questions, keyword retrieval had left a needed table out of the baseline's prompt, and the model correctly declined to answer. The planner and vector retrieval supplied it.
- **The model critic found nothing.** It approved all 103 queries it saw. With the offline parser, the critic was what mattered most.
- **The redraft loop fixed one question.** Two drafts used PostgreSQL's `~*` operator, which the SQL guard refuses although it is harmless. Both were rewritten. The guard was left as it is, so that it isn't tuned on held-out questions.

How it differs from real API calls: each subagent answered 25 to 50 prompts in one context, apart from the last one, which had 2. Model latency and real token counts were not measured. The subagents were told not to open the labels, and their tool logs show that each opened only its own batch of prompts and its own answers. As a check on the scorer, matching the answers to the wrong questions gives 0 of 95.

The answers are recorded, so the scoring can be repeated without a model (this adds a line to the held-out log):

```bash
.venv/bin/python eval/run_eval.py --split test --modes baseline,enhanced --passes 1 --agent-answers eval/results/agent_answers_test.jsonl
```

A changed prompt, or a query result that comes back in another order, needs a new answer. [agent_provider.py](eval/agent_provider.py) explains how to collect them.

## Using the Claude API (optional)

```bash
.venv/bin/pip install -e '.[anthropic]'
```

Set `LLM_PROVIDER=anthropic` in `.env` and sign in with `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`. Each question then makes several billed calls and sends the question, schema cards, critic feedback and up to five result rows to the API. The default model, `claude-opus-5-6`, needs 30-day data retention. If a safety classifier declines a request, the API retries on a fallback model (`fallbacks="default"`).

**This path has not been run against the live API.** It is tested only against a fake HTTP transport. The run above used the same prompts, but not this client.

## Tests

On 24 December 2026, 145 tests passed with 83% line coverage. The least covered parts are `offline.py` (75%), and `cli.py` and `seed.py` (0%, exercised by the scripts instead). The database tests use the real PostgreSQL container.

- **SQL injection:** 41 hostile or malformed queries against the guard, then 9 writes and escalations sent straight to the database, to show the role holds without the guard.
- **Timeouts:** a slow query stopped by the server, and a request deadline.
- **Failures:** provider errors, database outage, bad revisions, the draft limit.
- **Concurrency:** single-flight cache, overlapping subtasks, 24 requests at once.

## Limitations

- The offline parser misses many phrasings, and most joins. A caveat is a hint, not a guarantee: 10 of 100 held-out answers were wrong with no warning.
- The embeddings hash words and word fragments, so they match spelling, not meaning. "Drunk driving" does not find "Alcohol Involvement".
- Cache and metrics live in one process. A second worker would have its own.
- Cached results can be up to `CACHE_TTL_S` old. That's fine for fixed fixtures, not for changing data.
- One optional shared API key, with no user accounts, rate limits or audit log. Keep it on localhost.
- The guard limits what can be read, not whether an answer is right. It also refuses some harmless SQL, such as the `~*` operator.

## Learn from it

- [Study guide](docs/STUDY_GUIDE.md): concepts, interview questions, and what you can honestly say about this project
- [Exercises](docs/EXERCISES.md): changes to make yourself
- [Data dictionary](docs/DATA_DICTIONARY.md)
