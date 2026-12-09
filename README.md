# AutoConnect: an AI service desk for car dealerships

AutoConnect reads a customer's WhatsApp or SMS chat with the service centre (Hinglish, Hindi or English) and returns one service ticket: what the customer wants, the car, the day and time they asked for (booked if it is free), urgent problems, buying interest and suspicious text. A service advisor checks and acts on the tickets in the cockpit at `/app`; the landing page is at `/`.

Built for the Trackaroo Round 2 take-home. The task is in [BRIEF.md](BRIEF.md); the starter kit's own README is in [docs/kit-README.md](docs/kit-README.md).

## Live

<!-- Thursday: live URL for / and /app, and the free-tier limits (cold starts, sleeping service). -->

## Run it

<!-- Thursday: .env from .env.example, docker compose up, the URLs, POST /process example. -->

## Check it

<!-- Thursday: bash check.sh (format, lint, types, tests, audit) and the browser test. -->

## Evaluation

<!-- Thursday: eval/harness.py splits, eval/make_results.py, what results.json holds and how it was measured. -->

## The cockpit (`/app`)

<!-- Thursday: what an advisor sees and does, keyboard shortcuts, screenshots. -->

## The landing page (`/`)

<!-- Thursday: one paragraph and a screenshot. -->

## Project layout

<!-- Thursday: agent/, web/app, web/landing, eval/, dev/selflabelled, tests/. -->

## How I used AI

<!-- Thursday: what Claude Code did and what I decided; the sessions are in ai-logs/. -->

## Maintenance

<!-- Thursday: how to update dependencies and what to check afterwards. -->

### The live demo (Render)

The live site is one free Render web service built from `deploy/Dockerfile` (Blueprint: `render.yaml`). The agent serves `/`, `/app`, `/process` and `/health`; the kit's mock tools run inside the same container on 127.0.0.1 only, so their `/admin` endpoints are not reachable from outside. Pushing `main` redeploys.

- `PUBLIC_DEMO=1` (set by the image) turns on the demo limits: a chat already in the queue returns its ticket with no AI call; new chats are limited to `DEMO_DAY_LIMIT` (20) a day in total, resetting with Gemini's daily quota at 13:30 IST, and `DEMO_HOUR_LIMIT` (3) an hour per visitor; chats over 30 messages are refused. The counters live in memory, so a restart resets them. Docker Compose and grading never set `PUBLIC_DEMO`.
- The queue starts with the 100 sample chats from `deploy/preload.json` (no AI calls). Rebuild it with `python deploy/make_preload.py <agent URL> [...]` against agents that have processed the chats.
- `LLM_API_KEY` is entered in the Render dashboard (`sync: false`). Use a key from its own Google AI Studio project, so visitors can never spend the quota used for evaluation.
- Free tier: the service sleeps after 15 minutes without visitors and takes about a minute to wake; 512 MB memory and 0.1 CPU (the container uses about 110 MB).

## Credits

<!-- Thursday: Schibsted Grotesk and JetBrains Mono (Google Fonts, SIL Open Font License); app logos from SVG Logos (CC0) and Lucide icons (ISC), listed in web/landing/assets/icons/icons-credits.json. -->
