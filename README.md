# MarketTwin

A crash test for startups. Given a launch budget, MarketTwin finds the cheapest evidence that could
change the decision, and recommends **Proceed**, **Test First** or **Don't Proceed**.

Nexus Hackathon 2027, Track 05: AI × Business.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node.js 20.9 or later. No API key is needed to start.

```sh
# Terminal 1
cd backend
uv sync
uv run uvicorn markettwin.api:app --port 8000

# Terminal 2
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. You can explore the sample launches straight away: change a price or
untick a source and the recommendation updates.

## Use real models

1. Copy `.env.example` to `.env`.
2. Set `MT_LLM_MODE=live` and add **your own** OpenDev key.
3. Restart the backend. **Test your own launch** and **Run the agents again** now work in the
   dashboard. Each run takes one to two minutes and uses your credits.

Results are saved to `cases/`, and the dashboard uses them from then on. Launches you enter yourself
are saved as `cases/my-*.json`. Git ignores those, because they may be confidential. You can also run
a sample from the terminal, in `backend/`: `uv run python -m markettwin fitness-app`.

**OpenDev rules:** never share a key, commit one, or put one on a public server. Accounts get banned
for it. A public demo must run with `MT_LLM_MODE=fake`, which serves the saved cases. The API also
refuses live runs that come from another machine.

## How it works

```
scenario + evidence → researcher → analyst → engine → reviewer → (one revision) → engine
```

- **Agents exchange checked data.** Invented evidence ids and missing assumptions are sent back.
- **The engine makes the decision**, not the model. See `backend/markettwin/engine/`.
- **Edits need no model.** Changing a price or removing evidence only reruns the engine, so the demo
  is instant and works offline.

| Folder | Contents | Owner |
|---|---|---|
| `backend/markettwin/contracts.py` | Shared data formats | Orchestration; agree changes as a team |
| `backend/markettwin/agents/` | Prompts, pipeline, model adapter | Orchestration |
| `backend/markettwin/engine/` | Calculations, flip points, test ranking | Financial modelling |
| `backend/markettwin/evidence/` | Scenario and evidence loading | Market data |
| `frontend/` | Dashboard | Frontend |
| `scenarios/`, `evals/hard/`, `backend/markettwin/evals/` | Test scenarios and comparison | Customer validation, orchestration |

If you change `contracts.py`, update `frontend/lib/types.ts` too.

## Do three agents beat one?

From `backend/`:

```sh
uv run python -m markettwin.evals.compare --runs 3
```

This gives one AI, one AI with the engine, and three agents with the engine the same evidence, rules
and token limit. In fake mode it only checks that the code runs.

The answer key comes from our own engine and invented scenarios. A good score means a setup applies
our method well. It does not prove that the method predicts real launches.

### The harder test

The six sample scenarios are too easy to separate the setups. `evals/hard/` has four launches with
messy, unlabelled evidence and an answer key that a teammate fills in by hand. Send them
[evals/hard/README.md](evals/hard/README.md).

```sh
uv run python -m markettwin.evals.compare --hard --runs 3
```

Each live comparison also saves a `-review.csv` in `evals/results/`. It lists the suggested tests in
random order without naming the setup. Have someone answer the two yes/no columns, then run:

```sh
uv run python -m markettwin.evals.compare --tally ../evals/results/<name>-review.csv
```

## Checks

```sh
cd backend && uv run pytest && uv run ruff check . && uv run ruff format --check .
cd frontend && npm run lint && npm run build
```

## Known limits

- Every sample uses invented numbers. MarketTwin does not search the web yet: for your own launch it
  only knows the facts you type in.
- The ranges used for weak evidence, and the 30% cap on test spending, are our own judgement. They
  are set at the top of `engine/decide.py`.
- The engine models a single launch budget. It ignores word of mouth and reinvested profit.
