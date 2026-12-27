# Prompt Optimizer

> **🌐 [Try the Live Demo →](https://mantavyamaan.github.io/Prompt_optimizer/docs/)**

Prompt Optimizer is a local-first system for improving and serving task-specific LLM prompts with evidence instead of guesswork. Its browser experience is a **Prompt Architect**: describe an outcome and it returns a detailed, portable prompt you can paste into a capable LLM. The project also includes a separate structured-extraction benchmark used to exercise the optimization machinery.

It is not a foundation model or a training pipeline. It is the measurement, optimization, and serving layer around a model you choose. By default it uses **local Ollama with `llama3.1:latest`**; a user can temporarily override that with their own OpenAI-compatible API key in the browser UI.

## What it does

1. **Synthetic test cases:** the server asks your model for new, difficult test cases until each benchmark has 150. A case is kept only if its right answer can be found in its own text and the case is not a copy of another one.
2. **Prompt variants:** each round changes one module of the champion prompt, with a rewrite from a fixed set, new examples, or a module taken from an earlier variant that did better than its parent (crossover). Thompson sampling prefers the kinds of change that beat the champion before.
3. **Few-shot auto-discovery:** difficult train cases that the champion solved become examples in new variants. Holdout and vault cases never do.
4. **A/B testing on real ratings:** 10% of the messages go to a candidate that passed the gate. It must reach an average of 85/100 and at least the champion's own average.
5. **Learning from poor ratings:** an idea whose answer you rated below 50 becomes a train case, so the next variants are tried on it.
6. **Background evolution:** a loop runs these steps every five minutes while the server is on.

## System at a glance

| Layer | Purpose |
| --- | --- |
| Browser UI | Premium interface for sending requests, viewing traces, and giving 0-100 satisfaction scores. |
| Serving plane | FastAPI endpoint that compiles the current champion and sends 10% of the messages to the candidate of a running A/B test. |
| Evaluation plane | Deterministic metrics, synthetic adversarial cases, and SQLite persistence. |
| Optimization plane | One-module variants, crossover, few-shot auto-discovery, and a background loop. |
| Safety plane | Holdout isolation, hard quality fences, an A/B test on ratings, and a vault check before a promotion. |

## Project layout

```text
auto_evolve.py      # Background loop: test data, A/B test, optimization rounds
optimizer/
├── serve.py        # FastAPI app, model selection, browser UI endpoints
├── static/         # Prompt Optimizer UI: HTML, CSS, and browser-side JavaScript
├── compiler.py     # Strict prompt rendering and version hashes
├── runner.py       # Async, idempotent benchmark execution
├── evaluators.py   # Deterministic metrics for JSON records and for prompts
├── analyzer.py     # Which metrics the champion fails most
├── generator.py    # Single-module prompt mutations, Thompson sampling, deduplication
├── gate.py         # Train margin, fences, and sequential promotion decision
├── stats.py        # Confidence sequence, sign test, detectable effect
├── cycle.py        # One optimization round, proposals, promotion, vault check
├── synthetic.py    # Test cases from your model and from poorly rated ideas
├── seed.py         # Extraction benchmark plus the serving Prompt Architect champion
├── selftest.py     # A/A test and planted winner
├── backends.py     # Mock model and OpenAI-compatible HTTP backend
└── cli.py          # Commands for seed, run, review, promote, and vault checks
```

## How a prompt becomes champion

1. **Train margin:** the best variant of a round must beat the champion by 0.03 on the train cases.
2. **Holdout:** both prompts answer the same cases, which are never used to write variants, in batches of five and in shuffled order. A 95% confidence sequence on the paired differences is checked after every batch, so the test can stop early without raising the error rate. Its lower bound must be above zero after at least 20 cases.
3. **Fences:** format validity may not fall by more than 0.01, the score on adversarial cases by more than 0.02, and the 95th percentile of the model's own answer time must stay under 30 seconds. Both prompts are compared on the same cases.
4. **A/B test:** a passing candidate for the Prompt Architect gets 10% of the messages. Candidates take turns. It wins with an average rating of at least 85 that is no lower than the champion's, once both have five ratings since the test began. A candidate that has not won after 20 ratings is dropped.
5. **Vault:** before it takes over, it answers the vault cases, which nothing else uses. A lower average than the champion's stops the promotion.

What this can and can't show:

- The 5% error rate is for each challenger. A loop that tests hundreds of them will let one through now and then, which is why the A/B test and the vault come after it.
- A small holdout only confirms large gains. If a variant breaks nothing, 31 cases (the default) confirm a gain of about 0.27, and 92 cases a gain of about 0.10. If it also breaks one case in ten, they need about 0.48 and 0.20.
- If the model service fails during a round, nothing is judged. An outage never counts against a prompt.

### What the scores measure

- **Extraction:** the share of keys that are right. A missing key and an invented key both cost points.
- **Prompt Architect:** the "Copy-ready prompt" heading (a quarter), a code block (a quarter), and the eight parts of a good prompt in it (half): role, objective, context, requirements, constraints, deliverables, quality bar, and output format. A part with its own heading counts fully, one that is only mentioned counts half. This measures if a prompt is complete, not how well it works in the end. Your ratings cover that.

## Requirements

- Windows PowerShell instructions are provided below; Python 3.11+ is required.
- An internet connection is needed only to install Python packages or call an external model provider.
- Install and run Ollama locally for the default model path, or use a compatible API key from the browser UI.

## Run it locally

From the project folder, create an isolated environment and install the application:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Seed the local SQLite database with the extraction benchmark and the Prompt Architect champion:

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli seed
```

Start the web application:

```powershell
.\.venv\Scripts\python.exe -m uvicorn optimizer.serve:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). On first use, the app can also bootstrap its Prompt Architect champion automatically.

### Default local model: Ollama

Prompt Optimizer uses Ollama at `http://127.0.0.1:11434` by default and requests `llama3.1:latest`. Install and start Ollama, then make the model available before launching Prompt Optimizer:

```powershell
ollama pull llama3.1:latest
ollama serve
```

In another PowerShell window, start Prompt Optimizer with the Uvicorn command above. If you use another Ollama model, override it before starting Uvicorn:

```powershell
$env:OLLAMA_MODEL = "your-local-model:latest"
```

## Connect a real model

The browser never receives model credentials. It calls FastAPI, and FastAPI calls your provider from the server process.

For an application-wide server provider, set these variables in the same PowerShell window **before** starting Uvicorn:

```powershell
$env:OPTIMIZER_BACKEND = "http"
$env:OPTIMIZER_BASE_URL = "http://localhost:11434"
$env:OPTIMIZER_MODEL = "your-model-name"
$env:OPTIMIZER_API_KEY = "x"
.\.venv\Scripts\python.exe -m uvicorn optimizer.serve:app --reload
```

The configured provider must expose the OpenAI-compatible route below. An address that already ends in `/v1` works too:

```text
POST {OPTIMIZER_BASE_URL}/v1/chat/completions
```

For a provider that does not require authentication, leave `OPTIMIZER_API_KEY` as `x`. For a provider that does, replace it with its key. Do not put this key in `optimizer/static/app.js` or in the browser.

### Let a user use their own API key

In the UI, choose **Model** in the top right. The panel defaults to Ollama. To use another provider for the current browser tab, enter its compatible base URL, model name, and API key, then select **Use this API key**.

That selection automatically overrides Ollama for all new messages in that tab. The key is held only in page memory and is sent to the local FastAPI server only when making a request to the selected provider. Prompt Optimizer does not store the key in SQLite, browser storage, traces, or logs. Choosing **Use Ollama instead** immediately clears the in-memory key and returns to `llama3.1:latest`.

### Example: Ollama

Use an Ollama installation that exposes an OpenAI-compatible endpoint, then adapt the model name to one installed locally:

```powershell
$env:OPTIMIZER_BACKEND = "http"
$env:OPTIMIZER_BASE_URL = "http://localhost:11434"
$env:OPTIMIZER_MODEL = "llama3.1:latest"
$env:OPTIMIZER_API_KEY = "x"
.\.venv\Scripts\python.exe -m uvicorn optimizer.serve:app --reload
```

If your local provider uses a different route or request schema, add a small backend adapter in `optimizer/backends.py`; keep credentials and network access in that server-side adapter.

## Use the browser UI

The Prompt Optimizer interface includes:

- A focused Prompt Architect screen with sample requests to get started, and a 3D view of the eight parts of your prompt.
- The model that answers, and a dialog to use your own provider for the session.
- For the last response: how many of the eight prompt parts were found, the latency, and the trace identifier.
- A 0-100 rating for each response. It is stored locally and drives the A/B test.
- A "New prompt" action (Ctrl K) that clears the visual session without deleting stored traces.

The seeded champion is designed to create robust prompts. Describe your desired end result, audience, constraints, and output when you know them; it will turn that into a copy-ready prompt. For example:

```text
Create an original multi-vendor marketplace website with a polished shopping experience, seller onboarding, search, cart, checkout, order management, and an admin panel. I need a complete full-stack build plan and production-ready implementation guidance.
```

## Continuous Background Evolution

When you start the web server (`uvicorn optimizer.serve:app`), it also starts the loop in `auto_evolve.py`. Every five minutes, for each category, it:

1. adds poorly rated ideas to the train cases, and synthetic cases while there are fewer than 150,
2. decides the running A/B test, if both prompts have enough ratings,
3. runs one optimization round: find the most common failures, make up to six one-module variants, score them on the train cases, and send the best one through the gate.

A message in the browser always goes first: it interrupts the background requests, and they start again afterwards.

The rewrites come from a fixed set in `generator.py`. Once they are used up for a champion, only new examples and crossover remain, until another prompt takes over. Add your own texts to `ADDITIONS` and `REPLACEMENTS` to give it more to try.

Only the Prompt Architect gets messages, so only its candidates can win by ratings. A better extraction prompt waits for your review.

## Manual CLI Controls

If you prefer to manually step through the process, the original CLI commands are still available:

### 1. Run one manual cycle

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli run --live
```

`--live` uses your configured model. Without it, a mock model answers. That is quick and needs no Ollama, but it only shows how the machinery works, because the mock's answers say nothing about a prompt's quality. `vault-check` has the same option.

### 2. Review proposed candidates

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli review
```

Review candidate mutation notes and any proposal that passed the statistical gate. A proposal is not deployed by itself unless it wins the A/B test. A proposal against an older champion is left out, because it says nothing about the current one.

### 3. Promote a reviewed candidate

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli promote extraction <prompt-id>
```

This retires the previous champion for the category and promotes the reviewed candidate. A running server uses it from the next message on. Substitute `<prompt-id>` with an ID shown by `review`.

### 4. Run a vault regression check

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli vault-check extraction <old-champion-id> <candidate-id> --live
```

Vault data is never used to choose a candidate. It is a post-review regression guardrail. If it detects a regression, roll back by promoting the prior champion:

```powershell
.\.venv\Scripts\python.exe -m optimizer.cli rollback extraction <old-champion-id>
```

## Verify the system

Run the test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Run the built-in statistical checks:

```powershell
.\.venv\Scripts\python.exe -m optimizer.selftest
```

The self-test uses the mock model and a database of its own. It performs two checks and takes about a minute:

- **A/A null:** 200 harmless edits of the champion, which are no better than it, go straight to the holdout test. At most 5% may pass. (The latest run: 0 of 200.)
- **Planted winner:** a deliberately superior mock prompt should become eligible for human review.

## HTTP API

The browser UI calls these same local endpoints.

| Method | Route | Description |
| --- | --- | --- |
| `GET` | `/` | Prompt Optimizer browser interface. |
| `GET` | `/health` | Active model, where it runs, and availability of the API-key override. |
| `POST` | `/query` | Runs a user request through the current champion. |
| `POST` | `/feedback` | Saves feedback against a prior response trace. |
| `GET` | `/traces` | The latest responses, without the prompt version, so that the A/B test stays blind. |
| `POST` | `/conversations` | Creates a conversation that later queries can refer to. |

Example request from PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/query `
  -ContentType "application/json" `
  -Body '{"text":"Create a portable prompt for an LLM to design a complete customer-feedback analysis workflow."}'
```

## Data and safety notes

- The default database is `optimizer.db` in the project directory. Set `OPTIMIZER_DB` before starting the app to use another location.
- Prompt versions, benchmark cases, evaluation results, traces, and feedback are stored in SQLite locally by default.
- Dataset split discipline matters: keep train, holdout, and vault examples separate. Do not put holdout/vault cases into prompt examples or failure analysis.
- Use only non-sensitive data with third-party model providers unless you have confirmed their retention and processing terms.
- "Parts found" in the UI says how complete a prompt is, not that its content is right. Verify consequential outputs.

## Extending beyond extraction

To add a new task category, define its cases and deterministic evaluator(s), seed a baseline champion, then update routing. The extension points are:

1. Add category-specific metrics to `optimizer/evaluators.py`.
2. Add benchmark cases with stratified difficulty and split assignments.
3. Seed a category champion in `optimizer/seed.py`.
4. Extend `classify()` in `optimizer/serve.py`.
5. Run the self-tests and add task-specific regression tests before trusting promotions.

The crucial principle is unchanged: optimize prompts only against evidence you are allowed to inspect, and promote only with a reviewable record of improvement.
