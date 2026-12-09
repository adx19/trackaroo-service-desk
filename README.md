# AutoConnect: an AI service desk for car dealerships

AutoConnect reads a customer's WhatsApp or SMS chat with the service centre (Hinglish, Hindi or English) and returns one service ticket: what the customer wants, the car, the day and time they asked for (booked if it is free), urgent problems, buying interest and suspicious text. A service advisor checks and acts on the tickets in the cockpit at `/app`; the landing page is at `/`.

Built for the Trackaroo Round 2 take-home. The task is in [BRIEF.md](BRIEF.md); the starter kit's own README is in [docs/kit-README.md](docs/kit-README.md).

## Live

**https://autoconnect-0yhr.onrender.com**

- `/` is the landing page, `/app` is the cockpit, `/health` shows that the service is up.
- It runs on Render's free tier. The service sleeps after 15 minutes without visitors and takes about a minute to wake up. The first page load can be slow.
- It is a public demo. The 100 sample chats are already loaded. New chats are limited to 20 a day in total and 3 an hour per visitor.

## Run it

You need Docker and a free AI key (the default is Google Gemini).

```bash
cp .env.example .env        # then set LLM_API_KEY in .env
docker compose up --build
```

`.env` also holds `LLM_PROVIDER` and `LLM_MODEL` (defaults: `gemini` and `gemini-3.5-flash-lite`). Compose starts two services:

- Agent on <http://localhost:8000>: `/process` (one chat in, one ticket out), `/app` (cockpit), `/` (landing page), `/health`.
- Mock tools (the kit's calendar and ticket service) on <http://localhost:8081>.

Try one sample chat (this makes one AI call and books a slot in the mock calendar):

```bash
curl -s -X POST http://localhost:8000/process \
  -H "Content-Type: application/json" \
  --data @dev/labelled/threads/D001.json
```

The agent never calls the mock tools' `/admin` endpoints. Only the evaluation scripts reset the mock tools.

## Check it

```bash
bash check.sh
```

This runs, in order: `ruff format --check`, `ruff check`, `mypy`, `pytest -q` and `pip_audit` on `requirements-dev.txt`. It needs a `.venv` with `requirements-dev.txt` installed. Tests that need the mock tools or the cockpit skip themselves when those are not running. `bash check.sh --py315` also runs the tests inside the `python:3.15-slim` image (the agent image's Python), which needs Docker.

The browser smoke test opens `/app` in Chromium, never submits a chat and spends no AI calls. Start the agent with `docker compose up -d --build` and make sure it has at least one ticket (open `/app` and add a sample chat), then:

```bash
PLAYWRIGHT_BROWSERS_PATH=0 pytest -m browser
```

It uses `http://localhost:8000` (change it with `COCKPIT_URL`) and skips itself if the agent, a ticket or Chromium is missing. Install the browser with `PLAYWRIGHT_BROWSERS_PATH=0 python -m playwright install chromium`.

## Evaluation

`results.json` holds the five numbers the brief asks for, from the reported run (run 3):

| intent_f1 | field_accuracy | escalation_recall | avg_llm_calls | avg_tokens |
|---|---|---|---|---|
| 0.943 | 0.965 | 1.000 | 1.000 | 1673 |

- **Chats:** 60, the held-out 20 (`heldout` in `eval/splits.json`) plus 40 self-labelled chats (`D061` to `D100`, labels in `dev/selflabelled/labels`). I made three rule fixes after looking at the self-labelled 40; the held-out 20 stayed clean (see the honesty notes below).
- **How:** cold (no saved AI answers), mock tools at the default failure rate and delay, one run through the kit's `run_dev.py` and `score.py`.
- **Reproduce:** with `requirements-dev.txt` installed and a key in `.env`, run `docker compose up -d --build`, then `python eval/make_results.py`. It is the only thing that writes `results.json`. It refuses to write it if any answer came from the dev cache or if the run would pass the model's free daily request quota. It uses at most about 66 AI requests.
- **Dev harness:** `python eval/harness.py --split tune|heldout|self|all` scores a split and lists the errors per field. For tuning, `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build` saves AI answers per prompt version, so reruns after rule-only changes cost no quota. Never use it for `results.json`.

The honesty notes (what was changed after each run, the missed chat that timed out, the calendar effect) are in [DECISIONS.md](DECISIONS.md) and [eval/final/run-log.md](eval/final/run-log.md).

## The cockpit (`/app`)

The cockpit is where a service advisor works through the day's tickets. It uses plain words, not engineering terms.

- **Ticket list (left):** filters All, Needs you (urgent or unsure), Booked, Waiting (for the customer to give a day or time) and Yours (tickets you took over), plus a search by car, number plate or ticket.
- **Chat (middle):** the customer's chat, with the words that led to the ticket in colour: date and time, urgent problem, wants to buy, suspicious text and car. Each colour can be switched off.
- **Ticket (right):** what the customer wants, car, problem, how urgent, mood and booking. A box at the top says what happened and "Next:" what to do.
- **Why? (how AutoConnect decided):** the warning words it found, why a ticket is not finished, each check it made in order (with retries and times), and what the ticket cost in AI calls and tokens.
- **Take over this ticket / Give back to AutoConnect:** AutoConnect never replies to customers. You do.
- **Numbers at the top:** AI calls per ticket, AI text per ticket (tokens) and the time to make a ticket, over the last 20 tickets.
- **Add a customer chat:** pick a sample chat or paste one, and AutoConnect makes the ticket.
- **Help** explains all this inside the app. Keys: `J` / `K` next and previous ticket, `H` take over or give back, `W` jump to Why?, `N` add a chat, `/` search, `1` to `5` the filters, `?` help, `Esc` close a box.

## The landing page (`/`)

The landing page, "AI service desk for car dealers", explains what AutoConnect does for service heads: one service ticket for every WhatsApp or SMS chat, the visit the customer asked for booked, and legal threats and angry customers flagged to a person. It shows the cockpit, the four jobs it takes off the desk, how a chat becomes a ticket, the tools it works with, and answers to common questions.

## Project layout

- `agent/`: the service. `app.py` (routes), `pipeline.py` (one chat to one ticket), `booking.py`, `rules/` (dates, vehicle and phone details, evidence checks, signals), `llm/` (AI client and prompt), `tools/` (mock tools client).
- `web/app/`: the cockpit. `web/landing/`: the landing page.
- `eval/`: `harness.py`, `make_results.py`, `splits.json`, the kit's `run_dev.py` and `score.py`, and `final/` (scores and the log of the three final runs).
- `dev/selflabelled/`: labels for 40 more chats (D061 to D100), written blind by Claude and spot-checked by me; `dev/labelled/` is the kit's.
- `deploy/` and `render.yaml`: the live demo.
- `tests/`: unit, integration and browser tests.
- `schema/`: the kit's ticket and chat schemas.
- `mock-tools/`: the kit's mock tools, unchanged.

## How I used AI

I used Claude Code (Claude Opus) to plan the work, write the code and tests, run the evaluation and build the pages. The full sessions are in [ai-logs/](ai-logs/). The decisions below were mine:

- I chose the model by a bake-off, with free daily quota fit first and accuracy second.
- I named the product AutoConnect and asked for plain words on screen, so non-technical users can follow it.
- I relabelled D062: a dealer delivering the car back is not a booking.
- I asked for honest numbers: no tuning on the reported chats, and all three final runs kept. I chose which fixes to make after run 1 and run 2, and to disclose them.
- I set the public demo limits, and I push only after reviewing the work.

## Maintenance

Python packages are pinned to exact versions in `agent/requirements.txt` (the service) and `requirements-dev.txt` (tests, linting, audit; it includes the agent file). To update:

1. Change one pin at a time.
2. Run `bash check.sh`. It includes `pip_audit`, so known vulnerabilities fail the check.
3. Run `python eval/harness.py --split tune` against an agent started with the dev cache (see Evaluation) and compare the scores with before.
4. Rebuild with `docker compose up -d --build`.

### The live demo (Render)

The live site is one free Render web service built from `deploy/Dockerfile` (Blueprint: `render.yaml`). The agent serves `/`, `/app`, `/process` and `/health`; the kit's mock tools run inside the same container on 127.0.0.1 only, so their `/admin` endpoints are not reachable from outside. Pushing `main` redeploys.

- `PUBLIC_DEMO=1` (set by the image) turns on the demo limits: a chat already in the queue returns its ticket with no AI call; new chats are limited to `DEMO_DAY_LIMIT` (20) a day in total, resetting with Gemini's daily quota at 13:30 IST, and `DEMO_HOUR_LIMIT` (3) an hour per visitor; chats over 30 messages are refused. The counters live in memory, so a restart resets them. Docker Compose and grading never set `PUBLIC_DEMO`.
- The queue starts with the 100 sample chats from `deploy/preload.json` (no AI calls). Rebuild it with `python deploy/make_preload.py <agent URL> [...]` against agents that have processed the chats.
- `LLM_API_KEY` is entered in the Render dashboard (`sync: false`). Use a key from its own Google AI Studio project, so visitors can never spend the quota used for evaluation.
- Free tier: the service sleeps after 15 minutes without visitors and takes about a minute to wake; 512 MB memory and 0.1 CPU (the container uses about 110 MB).

## Credits

- Fonts: Schibsted Grotesk and JetBrains Mono, from Google Fonts, under the SIL Open Font License.
- Icons: app logos (WhatsApp, Gemini) from [SVG Logos](https://github.com/gilbarbara/logos) (CC0, the marks belong to their owners) and line icons from [Lucide](https://github.com/lucide-icons/lucide) (ISC). Each file is listed in `web/landing/assets/icons/icons-credits.json`.
- The starter kit (mock tools, schemas, dev chats and eval scripts) is by Trackaroo.
