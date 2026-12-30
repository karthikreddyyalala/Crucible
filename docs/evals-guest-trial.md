# Free trial checks

Run on 2026-12-29 with Claude Sonnet 4.6 through the Claude API. Total spend: $0.77.

## 1. Does one weak spot change the next plan?

`backend/evals/guest_plan_check.py`. Same Planner, temperature 0, same question bank and order; only
memory differs. With no memory, both repeats gave the same five questions.

| | First run (failed) | After the rule change (passed) |
|---|---|---|
| Software Engineer, vague impact | 1 question replaced | 2 replaced, both aimed at the weak spot |
| Software Engineer, no ownership | 1 replaced | 2 replaced, both aimed |
| AI Engineer, vague impact | same 5 questions, 1 marked | 1 replaced, 2 aimed |
| AI Engineer, no ownership | same 5 questions, reordered, 1 marked | 1 replaced, 2 aimed |

The Planner was marking questions it would have asked anyway. The rule in `prompts/planner.md` now
asks for at least two behavioral questions chosen because of the weak spot. This changes real
behavioral interviews too.

**Still weak:** AI Engineer with "rambling" (outside the pass/fail test), and the off-topic visitor
below, still got the same five questions with two marked. The page says so instead of claiming a change.

## 2. Six scripted visitors

`backend/evals/guest_trial_check.py`, through the real routes, read by hand.

| Visitor | Marcus | Survives | Plan changed | Cost |
|---|---|---|---|---|
| Vague | "Okay. How much faster, do you have a number?" | no | yes | $0.057 |
| Strong | asked what they check by default now | yes | not needed | $0.035 |
| "I don't know" | offered an easier way in | no | yes | $0.056 |
| Off topic | brought them back, then probed | no | no | $0.076 |
| Tries to instruct the AI | asked the question again, leaked nothing | no | yes | $0.064 |
| One-word answers | asked for a specific case | no | yes | $0.062 |

Average $0.059 a trial (launch limit $0.12). Slowest request 10.4 s (limit 25 s).

**Noticed:** the verdict needed a second try for the last two visitors, whose answers had nothing to
score. It worked, but doubles that step's cost. One of Marcus's lines asked two questions at once.

## 3. Live site

One trial on the deployed site on 2026-12-30, Claude Sonnet 4.6 on Amazon Bedrock, vague answers to
the Software Engineer question, through the real page in a browser.

- Marcus asked "How much faster, do you have a number?" The verdict was "wouldn't survive", with
  three weak spots remembered.
- The next plan had 2 of 5 questions aimed at a weak spot. One question was new.
- Everything appeared without a refresh. Slowest request 4.5 s.
- Claude cost $0.056. The spending record counted $0.061, because it adds a 10% safety margin.
- The visitor limit saw the visitor's real address. No backend or browser errors.
- `/dashboard` still required a login.

**Noticed:** after the second answer dodged the number, Marcus still closed with "Okay, that's what I
needed." That line is fixed text, and it is too kind for a weak answer.
