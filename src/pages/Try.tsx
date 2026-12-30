import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { MotionConfig, motion } from "motion/react";
import { ArrowRight, CaretDown, Microphone, PaperPlaneRight, Stop } from "@phosphor-icons/react";
import { MagneticButton } from "@/components/MagneticButton";
import { PlanCompare } from "@/components/PlanCompare";
import { TopBar } from "@/components/TopBar";
import { TracePanel } from "@/components/TracePanel";
import { VerdictCard } from "@/components/VerdictCard";
import { useGuestTrial, type GuestState } from "@/hooks/useGuestTrial";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import recorded from "@/lib/guestExample.json";
import { formatDay, humanizeTag } from "@/lib/humanize";
import type { PlannedQuestion } from "@/types/contracts";

const MAX_CHARS = 1500;
const MAX_BYTES = 3000; // the server's second limit, for characters that take several bytes
const COUNT_FROM = 1300;

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent";
const QUIET_BUTTON = `inline-flex min-h-11 items-center gap-2 rounded-full border border-line-bright px-5 text-sm text-chalk tactile transition-colors hover:border-fog hover:bg-surface ${FOCUS}`;
const H2 = "font-display text-2xl font-bold tracking-tight text-white-pure";

const EXAMPLE_WHY: Record<Exclude<GuestState["example"], "">, string> = {
  daily_limit: "Live trials are used up for today.",
  full_now: "All live spots are taken right now. Try again in a few minutes.",
  visitor_limit: "You've used today's 3 trials.",
  unavailable: "Live trials are closed right now.",
  chosen: "",
};

export function Try() {
  const trial = useGuestTrial();
  const { state } = trial;
  const picking = state.phase === "loading" || state.phase === "pick" || !state.question;

  return (
    <MotionConfig reducedMotion="user">
      <div className="min-h-[100dvh]">
        <TopBar />
        <main className="mx-auto max-w-[1200px] px-5 py-12 sm:px-8 sm:py-16">
          <h1 className="font-display text-[clamp(2rem,4.5vw,3.2rem)] font-bold leading-[1.05] tracking-tight text-white-pure">
            Try one question
          </h1>
          <p className="mt-4 max-w-[58ch] font-sans text-[17px] leading-relaxed text-mist">
            Marcus asks a real interview question and pushes on your answer. Then you see whether it would hold up,
            and how it changes your next interview.
          </p>

          {picking ? (
            <PickRole trial={trial} />
          ) : (
            <>
              <div className="mt-10 grid gap-12 lg:grid-cols-[1.6fr_1fr]">
                <div className="min-w-0">
                  {state.example && <ExampleNote why={state.example} />}
                  <Conversation trial={trial} />
                </div>
                <Trace state={state} />
              </div>
              {/* Outside the grid, or the sticky trace slides over it. */}
              {(state.verdict || state.phase === "judging") && (
                <div className="mt-12">
                  <Results trial={trial} />
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </MotionConfig>
  );
}

type Trial = ReturnType<typeof useGuestTrial>;

function PickRole({ trial: { state, pick, retry, showExample } }: { trial: Trial }) {
  if (state.phase === "error") {
    return (
      <Problem copy="Marcus hit a snag." action="Try again" onAction={retry} onExample={showExample} />
    );
  }
  return (
    <section aria-labelledby="pick" className="mt-12 max-w-[820px]">
      <h2 id="pick" className="text-sm text-mist">Pick a question. You have {state.minutes} minutes from your first answer.</h2>
      {state.phase === "loading" ? (
        <div role="status" className="mt-4 divide-y divide-line border-y border-line">
          <span className="sr-only">Loading the questions</span>
          {[0, 1].map((i) => (
            <div key={i} className="space-y-3 py-7">
              <div className="h-3 w-32 animate-pulse rounded bg-surface-2" />
              <div className="h-5 w-4/5 animate-pulse rounded bg-surface-2" />
            </div>
          ))}
        </div>
      ) : (
        <ul className="mt-4 divide-y divide-line border-y border-line">
          {state.questions.map((q) => (
            <li key={q.roleKey}>
              <button
                type="button"
                onClick={() => pick(q.roleKey)}
                className={`group grid w-full grid-cols-[1fr_auto] items-center gap-6 py-7 text-left tactile ${FOCUS}`}
              >
                <span>
                  <span className="block text-xs text-accent">{q.roleLabel}</span>
                  <span className="mt-2 block font-sans text-lg leading-snug text-chalk sm:text-xl">{q.prompt}</span>
                </span>
                <ArrowRight size={20} aria-hidden className="text-mist transition-transform group-hover:translate-x-1 group-hover:text-chalk" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <button type="button" onClick={showExample} className={`mt-6 ${QUIET_BUTTON}`}>
        See a recorded example
      </button>
    </section>
  );
}

function ExampleNote({ why }: { why: Exclude<GuestState["example"], ""> }) {
  const day = formatDay(recorded.recordedAt, { year: "numeric", month: "long", day: "numeric" });
  return (
    <aside className="mb-8 border-l-2 border-accent pl-4 font-sans text-sm leading-relaxed text-mist">
      {EXAMPLE_WHY[why] && <p className="mb-1 text-chalk">{EXAMPLE_WHY[why]}</p>}
      <p>
        <span className="text-accent">Recorded example</span>
        {`, run on ${day}. The sample answers were written by us. Marcus, the verdict and the plans are real output.`}
      </p>
    </aside>
  );
}

function Conversation({ trial }: { trial: Trial }) {
  const { state } = trial;
  return (
    <section aria-label="Conversation">
      <div role="log" aria-live="polite" className="space-y-5">
        <Line who="marcus">{state.question?.prompt}</Line>
        {state.lines.map((l, i) => <Line key={i} who={l.who}>{l.text}</Line>)}
        {state.phase === "thinking" && <p className="shimmer-text text-sm">Marcus is thinking</p>}
      </div>
      {(state.phase === "answering" || state.phase === "thinking") && <AnswerBox trial={trial} />}
      {state.phase === "error" && !state.verdict && <TrialProblem trial={trial} />}
    </section>
  );
}

function TrialProblem({ trial: { state, retry, restart, showExample } }: { trial: Trial }) {
  const canRetry = state.error === "failed" || state.error === "out_of_order";
  return (
    <Problem
      copy={state.error === "expired" ? `This trial timed out after ${state.minutes} minutes.`
        : state.error === "trial_spent" ? "This trial has used its budget." : "Marcus hit a snag."}
      action={canRetry ? "Try again" : "Start again"}
      onAction={canRetry ? retry : restart}
      onExample={showExample}
    />
  );
}

function Line({ who, children }: { who: "marcus" | "you"; children: ReactNode }) {
  const marcus = who === "marcus";
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
      className={`grid gap-1 sm:grid-cols-[5rem_1fr] ${marcus ? "" : "sm:opacity-95"}`}
    >
      <span className={`text-xs leading-7 ${marcus ? "text-accent" : "text-mist"}`}>{marcus ? "Marcus" : "You"}</span>
      <p className={`max-w-[65ch] break-words font-sans text-[17px] leading-relaxed ${marcus ? "text-chalk" : "text-mist"}`}>
        {children}
      </p>
    </motion.div>
  );
}

function AnswerBox({ trial: { state, setDraft, send } }: { trial: Trial }) {
  const { draft } = state;
  const speech = useSpeechRecognition();
  const box = useRef<HTMLTextAreaElement>(null);
  const spokenAfter = useRef("");
  const busy = state.phase === "thinking";
  const tooLong = draft.length > MAX_CHARS || new TextEncoder().encode(draft).length > MAX_BYTES;
  const canSend = !busy && !tooLong && draft.trim() !== "";

  useEffect(() => box.current?.focus(), []);
  useEffect(() => {
    if (speech.listening && speech.transcript) setDraft(`${spokenAfter.current} ${speech.transcript}`.trim());
  }, [speech.listening, speech.transcript, setDraft]);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (!canSend) return;
    speech.stop();
    send(draft);
    box.current?.focus();
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
  };
  const toggleMic = () => {
    if (speech.listening) return speech.stop();
    spokenAfter.current = draft.trim();
    speech.start();
  };

  return (
    <form onSubmit={submit} className="mt-8 border-t border-line pt-6">
      <div className="flex items-baseline justify-between gap-4">
        <label htmlFor="answer" className="text-sm text-chalk">Your answer</label>
        {state.startedAt !== null && <TimeLeft until={state.startedAt + state.minutes * 60_000} />}
      </div>
      <textarea
        id="answer"
        ref={box}
        rows={5}
        value={draft}
        // Read-only, not disabled, so the cursor stays put while Marcus replies.
        readOnly={busy || speech.listening}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={onKeyDown}
        aria-describedby="answer-help answer-error"
        aria-invalid={tooLong || state.error !== ""}
        className={`mt-2 w-full resize-y rounded-2xl border border-line-bright bg-ink p-4 font-sans text-base leading-relaxed text-chalk transition-opacity ${busy ? "opacity-60" : ""} ${FOCUS}`}
      />
      <p id="answer-error" role="status" className="text-sm text-fail empty:hidden">
        {tooLong
          ? `${draft.length.toLocaleString("en-US")} of 1,500 characters. Shorten it to send.`
          : state.error === "conduct"
          ? "Let's keep it professional."
          : state.error === "invalid"
          ? "Answers need some text, up to 1,500 characters."
          : ""}
      </p>
      {!tooLong && draft.length >= COUNT_FROM && (
        <p className="text-xs text-mist">{`${draft.length.toLocaleString("en-US")} of 1,500 characters`}</p>
      )}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-4">
        <p id="answer-help" className="max-w-[46ch] font-sans text-[13px] leading-relaxed text-mist">
          Your answer is sent to Claude on Amazon Bedrock to run this trial. Don't include anything confidential.
        </p>
        <div className="flex items-center gap-3">
          {speech.supported && (
            <button
              type="button"
              onClick={toggleMic}
              disabled={busy}
              aria-label={speech.listening ? "Stop speaking" : "Speak your answer"}
              className={`grid h-11 w-11 place-items-center rounded-full border tactile transition-colors disabled:opacity-40 ${FOCUS} ${
                speech.listening ? "border-accent bg-accent/10 text-accent" : "border-line-bright text-chalk hover:bg-surface"
              }`}
            >
              {speech.listening ? <Stop size={18} weight="fill" aria-hidden /> : <Microphone size={18} aria-hidden />}
            </button>
          )}
          <button
            type="submit"
            disabled={!canSend}
            className={`inline-flex min-h-11 items-center gap-2 rounded-full bg-accent px-6 text-sm font-semibold text-void tactile transition-opacity disabled:opacity-40 ${FOCUS} focus-visible:ring-offset-2 focus-visible:ring-offset-void`}
          >
            Send
            <PaperPlaneRight size={16} weight="fill" aria-hidden />
          </button>
        </div>
      </div>
    </form>
  );
}

function TimeLeft({ until }: { until: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, []);
  const left = Math.max(0, Math.ceil((until - now) / 1000));
  return (
    <>
      <span role="timer" className={`text-xs ${left <= 60 ? "text-fail" : "text-mist"}`}>
        {`${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} left`}
      </span>
      {/* Read out once, not every second. */}
      <span role="status" className="sr-only">{left <= 60 && left > 0 ? "One minute left" : ""}</span>
    </>
  );
}

function Problem({ copy, action, onAction, onExample }: {
  copy: string;
  action: string;
  onAction: () => void;
  onExample: () => void;
}) {
  return (
    <div role="alert" className="mt-8 border-l-2 border-fail pl-4">
      <p className="font-sans text-[15px] text-chalk">{copy}</p>
      <div className="mt-4 flex flex-wrap gap-3">
        <button type="button" onClick={onAction} className={QUIET_BUTTON}>{action}</button>
        <button type="button" onClick={onExample} className={QUIET_BUTTON}>See a recorded example</button>
      </div>
    </div>
  );
}

function Trace({ state }: { state: GuestState }) {
  // Open beside the conversation on a wide screen, folded under it on a phone.
  const [open] = useState(() => typeof window.matchMedia !== "function" || window.matchMedia("(min-width: 1024px)").matches);
  return (
    <details open={open} className="group self-start lg:sticky lg:top-24">
      <summary className={`flex min-h-11 cursor-pointer items-center gap-2 text-sm text-chalk ${FOCUS}`}>
        How it decided
        <CaretDown size={14} aria-hidden className="text-mist transition-transform group-open:rotate-180" />
      </summary>
      <TracePanel steps={state.trace} phase={state.phase} />
    </details>
  );
}

function Results({ trial }: { trial: Trial }) {
  const { state, restart } = trial;
  const { question, verdict, plan } = state;
  const region = useRef<HTMLElement>(null);
  // The answer box has just gone, so move focus here instead of losing it. Not for the recording.
  const live = !state.example;
  useEffect(() => {
    if (live) region.current?.focus();
  }, [live]);

  const asked: PlannedQuestion = {
    id: "q1", type: "behavioral", prompt: question?.prompt ?? "", targetDifficulty: 3, weightedFromWeakness: false,
  };
  const tags = verdict?.remembered.recurringWeaknesses ?? [];
  return (
    <section
      ref={region}
      tabIndex={-1}
      aria-label="Results"
      aria-live="polite"
      aria-busy={state.phase === "judging" || state.phase === "planning"}
      className="scroll-mt-24 space-y-14 border-t border-line pt-12 focus:outline-none"
    >
      {verdict ? (
        <VerdictCard evaluation={verdict.evaluation} question={asked} index={0} />
      ) : (
        state.phase === "judging" && <Waiting label="Scoring your answer" lines={["w-64", "w-full", "w-11/12", "w-2/3"]} />
      )}

      {verdict && (
        <div>
          <h2 className={H2}>What it remembers</h2>
          {tags.length > 0 ? (
            <ul className="mt-4 flex flex-wrap gap-2">
              {tags.map((w) => (
                <li key={w.tag} className="rounded-md bg-surface-2 px-3 py-1.5 text-sm text-chalk">{humanizeTag(w.tag)}</li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 font-sans text-[15px] text-mist">No weak spots in this answer.</p>
          )}
        </div>
      )}

      {(plan || state.phase === "planning") && (
        <div>
          <h2 className={H2}>Your next interview</h2>
          <div className="mt-6">
            {plan ? (
              <PlanCompare plan={plan} hasWeakSpot={tags.length > 0} />
            ) : (
              <Waiting label="Planning your next interview" lines={["w-full", "w-10/12", "w-11/12", "w-9/12", "w-10/12"]} />
            )}
          </div>
        </div>
      )}

      {state.phase === "error" && <TrialProblem trial={trial} />}

      {state.phase === "done" && (
        <div className="flex flex-wrap items-center gap-4 border-t border-line pt-8">
          <MagneticButton to="/setup">
            Start a full interview
            <ArrowRight size={17} weight="bold" aria-hidden />
          </MagneticButton>
          <button type="button" onClick={restart} className={QUIET_BUTTON}>
            {state.example ? "Try it live" : "Try again"}
          </button>
        </div>
      )}
    </section>
  );
}

function Waiting({ label, lines }: { label: string; lines: string[] }) {
  return (
    <div role="status" className="space-y-4">
      <p className="text-sm text-accent">{label}</p>
      {lines.map((w, i) => <div key={i} className={`h-4 animate-pulse rounded bg-surface-2 ${w}`} />)}
    </div>
  );
}
