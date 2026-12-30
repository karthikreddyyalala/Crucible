import { useCallback, useEffect, useReducer } from "react";
import { GuestError, guestApi } from "@/lib/guestApi";
import recorded from "@/lib/guestExample.json";
import type {
  GuestClosedReason, GuestErrorCode, GuestExample, GuestInfo, GuestPlan, GuestQuestion, GuestReply, GuestVerdict,
  TraceStep,
} from "@/types/guest";

const STORAGE_KEY = "crucible.guest.v1";
const POLL_MS = 2000;
const GIVE_UP_MS = 75_000; // longer than the server's 65 s busy lease
const GIVE_UP_LOADING_MS = 8_000; // nothing has been paid for yet, so don't leave them waiting
const CLOSED: GuestErrorCode[] = ["daily_limit", "full_now", "visitor_limit", "unavailable"];
const example = recorded as GuestExample;

export type GuestPhase = "loading" | "pick" | "answering" | "thinking" | "judging" | "planning" | "done" | "error";

export interface GuestState {
  phase: GuestPhase;
  id: string;
  questions: GuestQuestion[];
  question: GuestQuestion | null;
  minutes: number;
  startedAt: number | null; // when the first answer was sent
  lines: { who: "marcus" | "you"; text: string }[]; // after the question
  draft: string;
  trace: TraceStep[];
  verdict: GuestVerdict | null;
  plan: GuestPlan | null;
  error: GuestErrorCode | "";
  failedAt: GuestPhase; // where retry() goes back to
  example: "" | GuestClosedReason | "chosen"; // why the recorded example is showing
}

type Action =
  | { type: "info"; info: GuestInfo }
  | { type: "pick"; roleKey: string }
  | { type: "draft"; text: string }
  | { type: "send"; text: string; now: number }
  | { type: "reply"; reply: GuestReply }
  | { type: "verdict"; verdict: GuestVerdict }
  | { type: "plan"; plan: GuestPlan }
  | { type: "error"; code: GuestErrorCode }
  | { type: "retry" }
  | { type: "restart" }
  | { type: "example"; why: GuestState["example"] };

const fresh = (): GuestState => ({
  phase: "loading", id: crypto.randomUUID(), questions: [], question: null, minutes: 10, startedAt: null, lines: [],
  draft: "", trace: [], verdict: null, plan: null, error: "", failedAt: "loading", example: "",
});

const recordedRun = (why: GuestState["example"]): GuestState => ({
  ...fresh(),
  phase: "done",
  question: example.question,
  lines: example.answers.flatMap((text, i) => [
    { who: "you" as const, text }, { who: "marcus" as const, text: example.replies[i].say },
  ]),
  trace: [...example.replies.flatMap((r) => r.trace), ...example.verdict.trace, ...example.plan.trace],
  verdict: example.verdict,
  plan: example.plan,
  example: why,
});

function onError(s: GuestState, code: GuestErrorCode): GuestState {
  if (s.phase === "thinking" && (code === "conduct" || code === "invalid")) {
    return { ...s, phase: "answering", error: code, draft: s.lines[s.lines.length - 1].text, lines: s.lines.slice(0, -1) };
  }
  // A closed door only matters before the trial has begun; later it's a passing fault.
  const begun = s.lines.some((l) => l.who === "marcus");
  if (CLOSED.includes(code)) {
    if (!begun) return recordedRun(code as GuestClosedReason);
    code = "failed";
  }
  return { ...s, phase: "error", error: code, failedAt: s.phase };
}

function reducer(s: GuestState, a: Action): GuestState {
  switch (a.type) {
    case "info":
      return a.info.open
        ? { ...s, phase: "pick", questions: a.info.questions, minutes: a.info.minutes }
        : recordedRun(a.info.reason || "unavailable");
    case "pick": {
      const question = s.questions.find((q) => q.roleKey === a.roleKey);
      return s.phase === "pick" && question ? { ...s, phase: "answering", question } : s;
    }
    case "draft":
      return { ...s, draft: a.text, error: "" };
    case "send":
      // The phase guard is what makes a double click one request.
      return s.phase === "answering" && a.text.trim()
        ? { ...s, phase: "thinking", draft: "", error: "", startedAt: s.startedAt ?? a.now,
            lines: [...s.lines, { who: "you", text: a.text.trim() }] }
        : s;
    case "reply":
      return { ...s, phase: a.reply.needsReply ? "answering" : "judging", trace: [...s.trace, ...a.reply.trace],
        lines: [...s.lines, { who: "marcus", text: a.reply.say }] };
    case "verdict":
      return { ...s, phase: "planning", verdict: a.verdict, trace: [...s.trace, ...a.verdict.trace] };
    case "plan":
      return { ...s, phase: "done", plan: a.plan, trace: [...s.trace, ...a.plan.trace] };
    case "error":
      return onError(s, a.code);
    case "retry":
      return s.phase === "error" ? { ...s, phase: s.failedAt, error: "" } : s;
    case "restart":
      return fresh();
    case "example":
      return recordedRun(a.why);
  }
}

function restore(): GuestState {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "") as GuestState;
    if (saved.id && saved.question && Array.isArray(saved.lines)) return { ...fresh(), ...saved };
  } catch {
    /* nothing saved, or not ours: start clean */
  }
  return fresh();
}

// The request each phase is waiting on. Asking again is always safe: the server stores every step
// and returns the stored result, so a refresh or a lost connection never pays twice.
function request(s: GuestState): (() => Promise<Action>) | null {
  switch (s.phase) {
    case "loading":
      return async () => ({ type: "info", info: await guestApi.info() });
    case "thinking": {
      const mine = s.lines.filter((l) => l.who === "you");
      const input = { trialId: s.id, roleKey: s.question?.roleKey ?? "", turn: mine.length, text: mine[mine.length - 1].text };
      return async () => ({ type: "reply", reply: await guestApi.reply(input) });
    }
    case "judging":
      return async () => ({ type: "verdict", verdict: await guestApi.verdict(s.id) });
    case "planning":
      return async () => ({ type: "plan", plan: await guestApi.plan(s.id) });
    default:
      return null;
  }
}

/** One no-account trial. Each result starts the next step, so the page updates by itself. */
export function useGuestTrial() {
  const [state, dispatch] = useReducer(reducer, undefined, restore);

  useEffect(() => {
    try {
      // Only a visitor's own trial is worth restoring.
      if (state.question && !state.example) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
      else sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      /* storage blocked: the trial still works, it just won't survive a refresh */
    }
  }, [state]);

  useEffect(() => {
    const ask = request(state);
    if (!ask) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const giveUp = Date.now() + (state.phase === "loading" ? GIVE_UP_LOADING_MS : GIVE_UP_MS);
    const run = async () => {
      try {
        const action = await ask();
        if (live) dispatch(action);
      } catch (e) {
        if (!live) return;
        const code = e instanceof GuestError ? e.code : "failed";
        if (code === "busy" && Date.now() < giveUp) timer = setTimeout(run, POLL_MS);
        else dispatch({ type: "error", code: code === "busy" ? "failed" : code });
      }
    };
    void run();
    return () => {
      live = false;
      clearTimeout(timer);
    };
    // One request per phase of one trial; everything else it needs is fixed once the phase starts.
  }, [state.phase, state.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (state.phase !== "answering" || state.startedAt === null) return;
    const left = state.startedAt + state.minutes * 60_000 - Date.now();
    const timer = setTimeout(() => dispatch({ type: "error", code: "expired" }), Math.max(0, left));
    return () => clearTimeout(timer);
  }, [state.phase, state.startedAt, state.minutes]);

  return {
    state,
    pick: useCallback((roleKey: string) => dispatch({ type: "pick", roleKey }), []),
    setDraft: useCallback((text: string) => dispatch({ type: "draft", text }), []),
    send: useCallback((text: string) => dispatch({ type: "send", text, now: Date.now() }), []),
    retry: useCallback(() => dispatch({ type: "retry" }), []),
    restart: useCallback(() => dispatch({ type: "restart" }), []),
    showExample: useCallback(() => dispatch({ type: "example", why: "chosen" }), []),
  };
}
