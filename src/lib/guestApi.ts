import type {
  GuestErrorCode, GuestExample, GuestInfo, GuestPlan, GuestReply, GuestVerdict,
} from "@/types/guest";
import { apiUrl, USE_MOCK } from "./api";
import recorded from "./guestExample.json";

export const guestExample = recorded as GuestExample;

export class GuestError extends Error {
  constructor(public readonly code: GuestErrorCode) {
    super(code);
    this.name = "GuestError";
  }
}

export interface ReplyInput {
  trialId: string;
  roleKey: string;
  turn: number;
  text: string;
}

function errorCode(status: number, body: unknown): GuestErrorCode {
  const code = (body as { detail?: { code?: GuestErrorCode } } | null)?.detail?.code;
  if (code) return code;
  // Not our server's words: the gateway gave up waiting or throttled. The step may still finish,
  // and asking again with the same trial never pays twice, so this counts as still working.
  if (status >= 500 || status === 429) return "busy";
  return status === 422 ? "invalid" : "failed";
}

// Public on purpose: no login token is ever sent with a trial.
async function call<T>(path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(`/api/guest${path}`), body === undefined ? undefined : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (res.ok) return (await res.json()) as T;
  } catch {
    throw new GuestError("busy");
  }
  throw new GuestError(errorCode(res.status, await res.json().catch(() => null)));
}

const real = {
  info: () => call<GuestInfo>(""),
  reply: (input: ReplyInput) => call<GuestReply>("/reply", input),
  verdict: (trialId: string) => call<GuestVerdict>("/verdict", { trialId }),
  plan: (trialId: string) => call<GuestPlan>("/plan", { trialId }),
};

// Demo mode (local, no backend): the recorded run plays back, whatever is typed.
const after = <T,>(value: T) => new Promise<T>((resolve) => setTimeout(() => resolve(value), 500));
const demo: typeof real = {
  info: () => after<GuestInfo>({ open: true, reason: "", minutes: 10, questions: [guestExample.question] }),
  reply: ({ turn }) => after(guestExample.replies[Math.min(turn, guestExample.replies.length) - 1]),
  verdict: () => after(guestExample.verdict),
  plan: () => after(guestExample.plan),
};

export const guestApi = USE_MOCK ? demo : real;
