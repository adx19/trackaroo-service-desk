# Decisions

<!-- One page at most. Written Thursday, after the final run; every number comes from results.json or eval/runs/final_*.score.json. -->

## Model and why

<!-- gemini-3.5-flash-lite: the bake-off (Groq gpt-oss-120b, gpt-oss-20b, qwen3.8-27b, Gemini Flash and Flash-Lite), daily fit first, accuracy second. -->

## Rate limits and quota

<!-- Free-tier limits per model, why 200 graded threads must fit one day, 429 handling, the dev cache and the quota guard. -->

## How it works

<!-- One AI call per chat (a second only to repair the JSON); dates, number plates, warning words, suspicious text, urgency and the summary in code; the idempotency key; never another slot. -->

## Tried and dropped

<!-- Groq models (token budget), a second low-confidence call, and the rest. -->

## Where it still fails

<!-- Per-field errors from the final run, with thread ids. -->

## How far to trust these numbers

<!-- results.json = held-out 20 + self-labelled 40, cold, default failure rate. The held-out 20 is not fully blind (all 60 labels were read to derive conventions). The 40 self-labels were written blind by Claude and spot-checked by me. -->
