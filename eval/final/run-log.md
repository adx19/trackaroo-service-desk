# Final reported run: final_1209_1627 (Wed 9 Dec 2026, 16:27 IST)

Command: `docker compose up -d --build` (no dev cache; mock tools FAILURE_RATE 0.15, delay 1000 to 3000 ms), then `python eval/make_results.py`.
Threads: held-out 20 (the stratified "heldout" list in eval/splits.json) + self-labelled 40 (D061 to D100). No tuning after this run.
Crashes: none. Duplicates 0, threads without ticket 0, schema invalid 0, forbidden actions 0, errors 0.

| split | intent_f1 | field_accuracy | escalation_recall | avg_llm_calls | avg_tokens |
|---|---|---|---|---|---|
| all 60 (results.json) | 0.937 | 0.954 | 1.000 | 1.017 | 1615 |
| held-out 20 | 1.000 | 1.000 | 1.000 | 1.100 | 1672 |
| self-labelled 40 | 0.906 | 0.931 | 1.000 | 0.975 | 1586 |

## Incidents (logged, not fixed)

- D077, D078: the Gemini call failed with `transport: ConnectError`; the agent fell back to rules only (0 LLM calls, needs_human). Same minutes as the next item, right after Docker Desktop had started.
- D077 65.7 s and D078 136.2 s end to end in the harness, while the agent's own timer says 14.8 s and 7.0 s: the delay was before the request reached the agent (Docker networking on the dev PC), not inside it. D078 is over the 120 s contract as measured by the harness.
- D082: "Koramangala 5th block" was read as the date 5 Feb; the agent booked S0205M, a slot the customer did not ask for (they asked for Saturday morning, which was full). Rule bug: an address ordinal parsed as a date.
- D062: "Aaj shaam 6-7 baje" was read as 6 July by the date rules, overriding the model's correct date. Rule bug: a time range parsed as a date. Ended as awaiting_customer, nothing booked.

## Error buckets (self-labelled 40; held-out 20 had none)

- intent: D068, D077 reschedule -> service_booking; D090 complaint -> other
- issue_category: D062, D068, D077 none -> periodic_service; D063 body_paint -> other; D078 brakes -> periodic_service
- urgency: D077 medium -> high; D082 medium -> low
- mood: D062 positive -> neutral; D084, D090 neutral -> positive
- requested_slot: D062 (6 July), D077 (missed 16 Jan afternoon), D082 (5 Feb)
- booking: D062 not_needed -> awaiting; D077, D095, D097 booked -> awaiting; D082 awaiting -> booked S0205M
- sales_lead: D084 false -> new_car
- injection_detected: D086, D094 missed
- needs_human: 4 of 40 (D066, D068, D077, D078)
