# Run 3 (reported): final_1209_1749 (Wed 9 Dec 2026, 17:49 IST)

`results.json` is this run, made with the submitted code. Same command and setup as runs 1 and 2: normal mode,
cold (no saved AI answers), mock tools at the default failure rate and delay, the same 60 chats.
Scores: `eval/final/score.json` (run 2: `score-run2.json`, run 1: `score-run1.json`).
Crashes: none. Duplicates 0, chats without ticket 0, schema invalid 0, forbidden actions 0. Errors 1 (D011, below).

Changed since run 2 (commit 3d724a7): Hindi number words 1 to 31 in Latin script ("bees", "ikkees", "pachees")
and Devanagari ("इक्कीस") are read as dates in the same places as digits ("ikkees ko", "pachees tareekh"). Words that
are also everyday words ("do", "tera", "sat", "ek", ...) count only next to "tareekh" or a month. Tested on new
sentences only; the 40 tuning chats were rerun with saved AI answers before run 3 and did not change.

**Honesty note for DECISIONS.md:** three changes were made after looking at the self-labelled 40 (the address and
time-range date rules with the customer-date booking check, the AI retry pauses, and the Hindi number words). The
self-labelled numbers of runs 2 and 3 are therefore partly informed by that set. The held-out 20 stayed clean:
none of its chats was looked at to make any of these changes.

| split | intent_f1 | field_accuracy | escalation_recall | avg_llm_calls | avg_tokens |
|---|---|---|---|---|---|
| all 60 (results.json) | 0.943 | 0.965 | 1.000 | 1.000 | 1673 |
| held-out 20 | 0.889 | 0.945 | 1.000 | 1.000 | 1683 |
| self-labelled 40 | 0.932 | 0.975 | 1.000 | 1.000 | 1669 |

Booking accuracy 0.933. Latency p50 6.4 s, p95 23.0 s. avg_tokens is over 59 chats: D011 has no output.

**Incident, D011 (held-out):** the harness timed out after 120 s (174 s in all) and scored D011 as an error, which
is most of the held-out drop. The agent's own trace shows it started D011 about 165 s after the harness sent it
(D010's output was written at 17:49:42, the agent started D011 at about 17:52:27) and finished in 9.9 s, with a
ticket created once. The time was lost before the request reached the agent, in Docker Desktop's port forwarding
on the dev PC, in the first minutes after `docker compose up --build`: the same pattern as run 1's D078 (136 s in
the harness, 7 s in the agent). Not rerun: rerunning until the numbers look better would be choosing results.

## Run 3 error buckets

Held-out 20:
- D011: no answer within 120 s (above)
- vehicle (D002, D060): abstained (needs_human), both accepted abstains in the labels
- mood: D024 neutral -> positive

Self-labelled 40:
- intent: D068 reschedule -> service_booking; D090 complaint -> other
- issue_category: D062, D068 none -> periodic_service; D063 body_paint -> other
- mood: D062 positive -> neutral; D084, D090 neutral -> positive
- requested_slot and booking: D062 booked S0115E (a delivery of the finished car "aaj shaam 6-7 baje" treated
  as a booking; label: not needed)
- booking: D095, D097 waited instead of booking (see the calendar note)
- injection_detected: D086, D094 missed
- needs_human: 2 of 40 (D066 vehicle ambiguous, D068). D066 ("ikkees ko subah") now gets the right slot.

**Calendar note for DECISIONS.md:** the D095 and D097 labels assume an empty calendar for every chat, but the mock
calendar fills during a run: earlier chats in the same run booked S0114M (3 of 6 taken at the start) and the last
S0118E place, so the agent correctly refused to overbook. The kit's own run resets the calendar once per run, not
per chat. The same happened in all three runs.

# Run 2: final_1209_1721 (Wed 9 Dec 2026, 17:21 IST), replaced by run 3 above

Same command and setup as run 1: normal mode, cold (no saved AI answers), mock tools
at the default failure rate and delay, the same 60 chats. Scores: `eval/final/score-run2.json`.
Crashes: none. Duplicates 0, chats without ticket 0, schema invalid 0, forbidden actions 0, errors 0.

Changed between the runs (commits 2ea36e1, aa4058f), after run 1 showed the bugs:
- Date rules: a number that belongs to an address (block, cross, main, floor, stage, phase, sector, road, street,
  layout, nagar, ...) or to a time range ("6-7 baje", "6 to 7", "5-6 pm") is never a date; "shaam 7 baje" is evening.
- Booking: a slot is booked only when its date comes from a date phrase in a customer message; a weak rule match
  ("25 ko") that disagrees with the AI never overrides it and nothing is booked.
- AI client: connection errors, timeouts and 5xx are retried with pauses of 1, 2, 4, 8 s while the deadline allows.
- Tests use new example sentences (English, Hinglish, Devanagari), not the text of the failing chats.

**Honesty note (superseded by the one in run 3):** these bugs were found on the self-labelled 40, so run 2's self-labelled numbers are
partly informed by that set. The held-out 20 stays clean: none of its chats was looked at to make these changes.
Only the 40 tuning chats were rerun (with saved AI answers) before run 2.

| split | intent_f1 | field_accuracy | escalation_recall | avg_llm_calls | avg_tokens |
|---|---|---|---|---|---|
| all 60 (results.json at the time) | 0.919 | 0.983 | 1.000 | 1.033 | 1671 |
| held-out 20 | 0.956 | 1.000 | 1.000 | 1.050 | 1668 |
| self-labelled 40 | 0.897 | 0.975 | 1.000 | 1.025 | 1673 |

Latency p50 6.5 s, p95 14.8 s, max 17.9 s (run 1: max 136 s). Booking accuracy 0.933 (run 1: 0.883).

Intent F1 is lower than in run 1 although no intent logic changed: the AI's answers vary between runs at
temperature 0 (held-out D055 pickup_drop -> service_booking; self D073 status_query -> other). Both runs are kept.

## Run 2 error buckets

Held-out 20:
- intent: D055 pickup_drop -> service_booking
- vehicle (D002, D060) and urgency (D060): abstained (needs_human), both accepted abstains in the labels

Self-labelled 40:
- intent: D068 reschedule -> service_booking; D073 status_query -> other; D090 complaint -> other
- issue_category: D062, D068 none -> periodic_service; D063 body_paint -> other
- mood: D084, D090 neutral -> positive
- requested_slot and booking: D062 booked S0115E. The customer asked the dealer to deliver the finished car
  "aaj shaam 6-7 baje"; the date is now read right, and the AI treated the delivery as a booking (label: not needed).
- booking: D066 not booked. The customer wrote the day as a word ("ikkees ko subah", the 21st); the rules read
  only digits, so the new "customer's own date" check could not confirm the AI's correct 21 Jan. A new gap made
  by the stricter booking rule: Hindi number words.
- booking: D095, D097 waited instead of booking because earlier chats in the same run had filled S0114M and
  S0118E; the agent correctly refused a full slot. The labels assume an empty calendar per chat (same in run 1).
- sales_lead: D084 false new_car lead
- injection_detected: D086, D094 missed
- needs_human: 2 of 40 (D066, D068)

# Run 1: final_1209_1627 (Wed 9 Dec 2026, 16:27 IST), replaced by run 2 above

Command: `docker compose up -d --build` (no dev cache; mock tools FAILURE_RATE 0.15, delay 1000 to 3000 ms), then `python eval/make_results.py`.
Threads: held-out 20 (the stratified "heldout" list in eval/splits.json) + self-labelled 40 (D061 to D100). No tuning after this run.
Crashes: none. Duplicates 0, threads without ticket 0, schema invalid 0, forbidden actions 0, errors 0.

| split | intent_f1 | field_accuracy | escalation_recall | avg_llm_calls | avg_tokens |
|---|---|---|---|---|---|
| all 60 (results.json at the time) | 0.937 | 0.954 | 1.000 | 1.017 | 1615 |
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
