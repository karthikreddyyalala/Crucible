// The no-account trial's shapes. Mirrors backend/models/guest.py.
import type { AnswerEvaluation, MemoryProfile, QuestionPlan } from "./contracts";

export type GuestClosedReason = "daily_limit" | "full_now" | "visitor_limit" | "unavailable";
export type GuestErrorCode =
  | GuestClosedReason
  | "expired"
  | "busy"
  | "out_of_order"
  | "conduct"
  | "invalid"
  | "trial_spent"
  | "failed";

export interface GuestQuestion {
  roleKey: string;
  roleLabel: string;
  prompt: string;
}

export interface GuestInfo {
  open: boolean;
  reason: "" | GuestClosedReason;
  minutes: number;
  questions: GuestQuestion[];
}

export interface TraceStep {
  agent: string;
  source: "model" | "code";
  note: string;
  model: string;
  latencyS: number;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
}

export interface GuestReply {
  say: string;
  needsReply: boolean;
  trace: TraceStep[];
}

export interface GuestVerdict {
  evaluation: AnswerEvaluation;
  remembered: MemoryProfile;
  trace: TraceStep[];
}

export interface GuestPlan {
  changed: boolean;
  before: QuestionPlan;
  after: QuestionPlan;
  trace: TraceStep[];
}

// A complete real run, captured by backend/evals/guest_trial_check.py --record.
export interface GuestExample {
  recordedAt: string;
  question: GuestQuestion;
  answers: string[];
  replies: GuestReply[];
  verdict: GuestVerdict;
  plan: GuestPlan;
}
