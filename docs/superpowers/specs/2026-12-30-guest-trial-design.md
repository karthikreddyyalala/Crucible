# Try one question: a real trial with no account

Date: 2026-12-30. Status: approved by Karthik, with a visible time limit added.

## Why

A hiring manager who clicks "Start an interview" today hits a login page. To see what makes
Crucible different they must make an account, paste a resume and a job description, and sit a
full interview. Most will leave first. This gives them the two things worth seeing, for real,
in about two minutes: Marcus pushing back on their own words, and one answer changing the next
interview.

## Goals

1. From the home page to a real question in two clicks, with no account and no resume.
2. Marcus's pushback, the verdict and the new question plan come from the real agents.
3. An engineer can see which agent ran, on which model, how long it took and what it cost.
4. Guest Claude usage never goes over $3 a day, even under abuse.
5. A visitor always sees something good: if live trials are closed, a recorded real run.

**Not in this version:** Marcus's voice or video (ElevenLabs and Tavus are billed outside the
$3), coding or system design trials, saving a trial to a new account, prompt caching (one or
two calls per trial would rarely pay it back), automatic deploys.

**This would be a failure even if it works:** scripted output passed off as live AI, a page
that claims a plan changed when it didn't, or a login wall in the middle.

## What the visitor sees

Home page: the main button becomes **Try one question**, with "No account needed." under it.
"Start an interview" stays beside it and still needs an account.

`/try`, after one answer:

```
+----------------------------------------------+---------------------------+
| Marcus   Tell me about a time you fixed a    | HOW IT DECIDED            |
|          problem nobody asked you to fix.    | Interviewer  Sonnet 4.6   |
| You      Our deploys were slow so we made    |   pushed back             |
|          them a lot faster.                  |   3.1 s  $0.02            |
| Marcus   Okay. Faster by how much?           | Evaluator    waiting      |
| [ your answer...                 mic  Send ] | Memory       waiting      |
|                                              | Planner      waiting      |
+----------------------------------------------+---------------------------+
  after the second answer, these appear by themselves, one at a time:
  1. Verdict   would it survive, why, what worked, one fix
  2. Remembered: "Vague impact"
  3. Your next interview    WITHOUT MEMORY  |  AFTER THIS ANSWER
                            5 questions     |  5 questions, the ones aimed at a
                                            |  weak spot are marked
  [ Start a full interview ]   [ Try again ]
```

(Example figures; the page shows the real ones.) On a phone it is one column, and "How it
decided" folds up under the conversation.

Nothing needs a refresh or an extra click: each result appears as its agent finishes.

Two roles, one question each, both from the reviewed question bank. Both can be answered from
memory by someone who came to look, not to prepare:

| Role | Question | Bank id |
|---|---|---|
| Software Engineer | Tell me about a time you fixed a problem nobody had asked you to fix. | `sde-beh-initiative-1` |
| AI Engineer | Tell me about a time a model's results looked too good to be true. | `aie-beh-too-good-1` |

Answers are typed, or spoken using the browser's own speech recognition. Up to 1,500 characters
(and 3,000 bytes, so unusual characters can't push a step past its ceiling).

## How a trial runs

The server owns the trial. The browser sends only a trial id it made (a UUID), the role, the
turn number and the visitor's text. It can never send a question, a prompt or a transcript, so
the page can't be used as a free chatbot.

| Step | What runs | Notes |
|---|---|---|
| Show the question | nothing paid | |
| Answer 1 | Interviewer | `follow_up`: pushback, wait for a reply |
| Answer 2 | nothing paid | Marcus closes with a fixed line |
| Verdict | Evaluator, then memory in code | |
| Next plan | Planner | separate request, because the gateway stops at 30 s |

Other decisions the Interviewer can make on answer 1:

- `clarify` (they asked him something): he answers, they reply, and he gets one more turn. Two
  Interviewer calls is the most a trial can have.
- `advance` or `complete` (nothing left to probe): the fixed closing line, then the verdict.

The fixed closing line: "Okay, that's what I needed. Give me a moment to go over it."

**Every step is stored before the browser gets it.** A refresh, a double click or a dropped
connection returns the stored result and never pays twice. A step in progress is marked busy
for 65 seconds (Lambda stops at 60), so a crashed step can be retried. 

**Time limit: 10 minutes, enforced by the server.** The clock starts with the first answer and is
shown on the page. After 10 minutes no more answers are accepted. A verdict and plan for answers
already sent can still finish for 2 more minutes, then the trial is closed for good. Time itself
costs nothing here (no voice or video runs), but the limit frees the spot for the next visitor.

**A slow step doesn't look like a failure.** If the gateway gives up at 30 seconds, the server can
still finish. The page keeps checking with the same trial id for up to 75 seconds and shows the
result when it lands.

**Memory is computed in code, and the page says so.** One answer gives one `MemoryProfile`:
each weakness tag once, today's average, and criteria scored 4 or more as strong areas. No
model call is needed to count to one.

**The two plans are a fair comparison.** Same Planner, model, temperature 0, profile, level
(mid), mode (behavioral), question order and bank, minus the question just answered. The only
difference is memory. The "without memory" plan is made once per role by the real Planner and
saved in the repo. The page marks questions the Planner says came from a weak spot. It does not
claim which weak spot, because the Planner doesn't say. Code compares the two lists of questions,
so the page says the plan changed only when it did. If a weak spot was noted but the questions came
back the same, it says "Marcus noted a weak spot, but the Planner kept the same questions this time."

**If the answer has no weak spots,** the Planner doesn't run. The page says "Nothing to carry
over from this answer, so your next plan stays the same" and shows the one plan.

## Spending: how $3 a day holds

Claude usage only, counted at list price plus 10% in case Bedrock charges more, per UTC day.

- One small stored record holds the day's spending: every trial and what it has been charged. The
  conversation itself is stored separately, one record per trial, so a busy day can't outgrow the
  database's 400 KB limit per record.
- Starting a trial needs **$0.50** free. That covers a trial's worst case.
- Before each paid step the step's ceiling is charged; when the step finishes, the charge drops
  to the real cost. If a step crashes, fails or needed a second try, the full ceiling stays charged.
- The Claude library's own hidden retries are turned off for trials, with a 25 second limit per try,
  so two tries really is the most that can be billed.

| Step | Ceiling | Output limit | Tries |
|---|---|---|---|
| Interviewer (up to 2 calls) | $0.14 each | 1,000 tokens | 2 |
| Evaluator | $0.12 | 1,000 tokens | 2 |
| Planner | $0.10 | 1,500 tokens | 2 |

- Unfinished live trials count as $0.50. Finished or expired ones count what they were charged.
- Two requests at once can't both take the last $0.50: the record is saved only if nobody else
  changed it since it was read, the way memory already works. No new AWS permission is needed.
- If trials in progress are holding the last of the money, new visitors are told to come back in a few
  minutes, not that the day is used up.
- If the record can't be read or saved, or a model has no known price, trials are closed.
- A test fails if a prompt grows past what its ceiling covers.

Expected cost is about $0.06 to $0.10 a trial, so roughly 25 to 40 a day. To be measured.
At most 6 trials can be in progress at once.

Needed first: `LLMClient` records only the last try's tokens when it retries, so costs are
undercounted. It must add them up.

**Per visitor:** 3 trials a day, counted by the address API Gateway reports, never a header the
visitor can set. The address is stored only as a hash with a random salt that changes daily. If
the address is missing, only the $3 limit applies.

**Off switch:** `INTERVIEWAI_GUEST_DAILY_USD=0`.

## When something goes wrong

| Case | What the visitor sees |
|---|---|
| Daily limit reached | The recorded example, with "Live trials are used up for today" |
| Trials are off, or the spending record can't be read | The recorded example, with "Live trials are closed right now" |
| All 6 live spots taken | The recorded example, with "All live spots are taken right now. Try again in a few minutes." |
| 3 trials used | The recorded example, with "You've used today's 3 trials" |
| Abusive text | "Let's keep it professional." Nothing is sent to the model and they can rewrite it |
| Empty or over 1,500 characters | Send is disabled with the reason; the server also checks |
| A step fails | "Marcus hit a snag." Try again, or see the recorded example. Their text is kept |
| Trial expired | "This trial timed out after 10 minutes." Start again |
| "I don't know", off topic, or trying to instruct the AI | Marcus handles it as he does today |

**The recorded example** is a complete real run captured before launch, shown with the same
components and always labeled "Recorded example" with its date. It says the sample answers were
written by us and that Marcus, the verdict and the plans are real output.

## Privacy

- Guest answers are set to delete after 24 hours. AWS does the deleting and can take a few days more.
  They are stored with no name, email or raw address. This uses the database's built-in expiry
  setting, which is free and must be switched on once at deploy. Saved accounts are not affected.
- Under the box: "Your answer is sent to Claude on Amazon Bedrock to run this trial. Don't
  include anything confidential."
- The Privacy page gets a guest section, including that spoken answers use the browser's own
  speech service.
- Every other endpoint, including voice, transcription, video and coaching, still needs login.
- Private interviewer notes, rubric anchors and prompts never reach the browser.

## Truthfulness fix on the home page

It says a weak spot comes up "until it stops showing up". Memory never drops one today, so this
becomes "Your next session asks more where you slipped." The adaptive loop, the next project,
can earn the old line back.

## Approaches considered

1. **Real agents on a small server-run trial (chosen).** Honest and hard to abuse. Costs money
   per visitor, so it needs the ledger.
2. **Scripted demo.** Free, and the code exists. But Marcus couldn't respond to their words,
   and an engineer would notice.
3. **Open the existing interview endpoints to guests.** Least new code. But those trust the
   browser for the question and transcript, so anyone could spend the budget on anything.

## Proof before launch

1. **Before building the page:** check that a weak spot really changes the plan. Ten Planner
   calls, including repeats with no memory to show how much plans vary by themselves. If it doesn't, stop and rethink that section.
2. **Before deploying:** six scripted visitors (vague, strong, "I don't know", off topic,
   instructing the AI, very short), read by hand. Records real cost and time, and gives us the
   recorded example.
3. **After deploying:** one real trial on the live site.

Launch only if: the vague visitor gets a pushback about their own words, no spoken verdicts or
private notes leak, the average trial costs $0.12 or less, every request finishes within 25
seconds, and all tests pass.

## Decisions made for you (say if you disagree)

- The button says "Try one question", not "90 seconds", until we've measured the time.
- Text only for Marcus, to stay inside the $3.
- 3 trials per visitor per day. A whole office can share one address, so it's a setting.
- The day resets at midnight UTC, which is 5 pm in Arizona.
