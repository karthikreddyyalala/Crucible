import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { GuestInfo } from "@/types/guest";

vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });

const api = vi.hoisted(() => ({ info: vi.fn(), reply: vi.fn(), verdict: vi.fn(), plan: vi.fn() }));
vi.mock("@/lib/guestApi", () => ({
  guestApi: api,
  GuestError: class GuestError extends Error {
    constructor(public code: string) {
      super(code);
    }
  },
}));
const speech = vi.hoisted(() => ({ supported: false, listening: false, transcript: "", start: vi.fn(), stop: vi.fn() }));
vi.mock("@/hooks/useSpeechRecognition", () => ({ useSpeechRecognition: () => speech }));
import { GuestError } from "@/lib/guestApi";
import example from "@/lib/guestExample.json";
import { Try } from "./Try";

const AI = { roleKey: "ai_engineer", roleLabel: "AI Engineer", prompt: "Tell me about a time a model's results looked too good to be true." };
const INFO: GuestInfo = { open: true, reason: "", minutes: 10, questions: [example.question, AI] };
const fail = (code: string) => new (GuestError as unknown as new (c: string) => Error)(code);
const user = userEvent.setup();
const show = () => render(<MemoryRouter><Try /></MemoryRouter>);
const box = () => screen.getByRole("textbox", { name: "Your answer" });

beforeEach(() => {
  sessionStorage.clear();
  Object.assign(speech, { supported: false, listening: false, transcript: "" });
  api.info.mockReset().mockResolvedValue(INFO);
  api.reply.mockReset().mockResolvedValueOnce(example.replies[0]).mockResolvedValue(example.replies[1]);
  api.verdict.mockReset().mockResolvedValue(example.verdict);
  api.plan.mockReset().mockResolvedValue(example.plan);
});

async function pickRole() {
  show();
  await user.click(await screen.findByRole("button", { name: /Software Engineer/ }));
}
async function answer(text: string) {
  await user.type(box(), text);
  await user.click(screen.getByRole("button", { name: "Send" }));
}

describe("Try", () => {
  it("offers both questions and puts the cursor in the answer box", async () => {
    show();
    expect(await screen.findByRole("button", { name: /AI Engineer/ })).toHaveTextContent(AI.prompt);
    await user.click(screen.getByRole("button", { name: /Software Engineer/ }));
    expect(box()).toHaveFocus();
    expect(screen.getByText("Your answer is sent to Claude on Amazon Bedrock to run this trial. Don't include anything confidential.")).toBeVisible();
  });

  it("runs from the first answer to the new plan without another click", async () => {
    await pickRole();
    await answer("We made deploys faster.");
    expect(await screen.findByText(example.replies[0].say)).toBeInTheDocument();
    expect(box()).toHaveFocus();
    expect(screen.getByRole("log")).toHaveAttribute("aria-live", "polite");
    expect(screen.getByRole("timer")).toHaveTextContent(/^\d+:\d\d left$/);
    await answer("25 minutes to 6.");
    expect(await screen.findByText(example.verdict.evaluation.survivalReasoning)).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Your next interview" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Results" })).toHaveAttribute("aria-live", "polite");
    // Busy would hold the verdict back from screen readers until the plan is ready.
    expect(screen.getByRole("region", { name: "Results" })).not.toHaveAttribute("aria-busy");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("timer")).toBeNull();
    expect(screen.queryByText("Show me a strong answer")).toBeNull();
    expect(screen.getByRole("link", { name: /Start a full interview/ })).toHaveAttribute("href", "/setup");
  });

  it("shows which agent ran, its time and cost, and that memory is computed in code", async () => {
    await pickRole();
    await answer("a");
    await screen.findByText(example.replies[0].say);
    await answer("b");
    await screen.findByRole("heading", { name: "Your next interview" });
    const row = (name: string) => within(screen.getByRole("listitem", { name }));
    expect(row("Interviewer").getByText("Pushed back on the answer")).toBeInTheDocument();
    expect(row("Interviewer").getByText("Sonnet 4.6")).toBeInTheDocument();
    expect(row("Interviewer").getByText("1.9 s, $0.022")).toBeInTheDocument();
    expect(row("Memory").getByText("Computed in code")).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Memory" }).textContent).not.toMatch(/\$|\d s/);
  });

  it("marks only the questions the Planner aimed at a weak spot", async () => {
    await pickRole();
    await answer("a");
    await screen.findByText(example.replies[0].say);
    await answer("b");
    const after = within(await screen.findByRole("list", { name: "After this answer" }));
    const marked = after.getAllByRole("listitem").filter((li) => li.textContent?.includes("Aimed at a weak spot"));
    expect(marked.map((li) => li.querySelector("p")?.textContent)).toEqual(
      example.plan.after.questions.filter((q) => q.weightedFromWeakness).map((q) => q.prompt));
    expect(within(screen.getByRole("list", { name: "Without memory" })).queryByText("Aimed at a weak spot")).toBeNull();
  });

  it.each([
    [[], "Nothing to carry over from this answer, so your next plan stays the same."],
    [example.verdict.remembered.recurringWeaknesses, "Marcus noted a weak spot, but the Planner kept the same questions this time."],
  ])("doesn't claim a change that didn't happen", async (recurringWeaknesses, sentence) => {
    api.verdict.mockResolvedValue({ ...example.verdict, remembered: { ...example.verdict.remembered, recurringWeaknesses } });
    api.plan.mockResolvedValue({ ...example.plan, changed: false, after: example.plan.before });
    await pickRole();
    await answer("a");
    await screen.findByText(example.replies[0].say);
    await answer("b");
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Without memory" })).toBeNull();
  });

  it("won't send blank or over-long answers, and counts near the limit", async () => {
    await pickRole();
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    await user.click(box());
    await user.paste("x".repeat(1299));
    expect(screen.queryByText(/of 1,500/)).toBeNull();
    await user.paste("x".repeat(202));
    expect(screen.getByText("1,501 of 1,500 characters. Shorten it to send.")).toBeInTheDocument();
    expect(send).toBeDisabled();
    await user.clear(box());
    await user.paste("\u{1F600}".repeat(751)); // under 1,500 by count of symbols, over 3,000 bytes
    expect(send).toBeDisabled();
  });

  it("hides the mic without browser speech, and otherwise fills the box, which stays editable", async () => {
    await pickRole();
    expect(screen.queryByRole("button", { name: "Speak your answer" })).toBeNull();
  });

  it("puts dictated words in the box", async () => {
    speech.supported = true;
    const view = show();
    await user.click(await screen.findByRole("button", { name: /Software Engineer/ }));
    await user.type(box(), "First,");
    await user.click(screen.getByRole("button", { name: "Speak your answer" }));
    expect(speech.start).toHaveBeenCalled();
    Object.assign(speech, { listening: true, transcript: "we split the job" });
    view.rerender(<MemoryRouter><Try /></MemoryRouter>);
    await waitFor(() => expect(box()).toHaveValue("First, we split the job"));
    speech.listening = false;
    view.rerender(<MemoryRouter><Try /></MemoryRouter>);
    await user.type(box(), "!");
    expect(box()).toHaveValue("First, we split the job!");
  });

  it.each([
    ["failed", "Marcus hit a snag.", "Try again"],
    ["expired", "This trial timed out after 10 minutes.", "Start again"],
    ["trial_spent", "This trial has used its budget.", "Start again"],
  ])("explains %s and offers a way out", async (code, copy, button) => {
    await pickRole();
    api.reply.mockReset().mockRejectedValue(fail(code));
    await answer("my words");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(copy);
    expect(within(alert).getByRole("button", { name: button })).toBeInTheDocument();
    expect(within(alert).getByRole("button", { name: "See a recorded example" })).toBeInTheDocument();
    expect(screen.getByText("my words")).toBeInTheDocument();
  });

  it("keeps the verdict on screen when only the plan fails", async () => {
    await pickRole();
    api.plan.mockReset().mockRejectedValueOnce(fail("failed")).mockResolvedValue(example.plan);
    await answer("a");
    await screen.findByText(example.replies[0].say);
    await answer("b");
    const alert = await screen.findByRole("alert");
    expect(screen.getByRole("region", { name: "Results" })).toContainElement(alert);
    expect(screen.getByText(example.verdict.evaluation.survivalReasoning)).toBeInTheDocument();
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "After this answer" })).toBeInTheDocument();
  });

  it("keeps abusive text for rewriting", async () => {
    await pickRole();
    api.reply.mockReset().mockRejectedValue(fail("conduct"));
    await answer("rude words");
    expect(await screen.findByText("Let's keep it professional.")).toBeInTheDocument();
    expect(box()).toHaveValue("rude words");
  });

  it.each([
    ["daily_limit", "Live trials are used up for today."],
    ["full_now", "All live spots are taken right now. Try again in a few minutes."],
    ["visitor_limit", "You've used today's 3 trials."],
    ["unavailable", "Live trials are closed right now."],
  ])("shows the labeled recording on %s", async (reason, copy) => {
    api.info.mockResolvedValue({ ...INFO, open: false, reason });
    show();
    expect(await screen.findByText("Recorded example")).toBeInTheDocument();
    expect(screen.getByText(copy)).toBeInTheDocument();
    expect(screen.getByText(/December 29, 2026/)).toBeInTheDocument();
    expect(screen.getByText(/The sample answers were written by us. Marcus, the verdict and the plans are real output./)).toBeInTheDocument();
    expect(screen.getByText(example.answers[0])).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});
