import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { GuestInfo } from "@/types/guest";

const api = vi.hoisted(() => ({ info: vi.fn(), reply: vi.fn(), verdict: vi.fn(), plan: vi.fn() }));
vi.mock("@/lib/guestApi", () => ({
  guestApi: api,
  GuestError: class GuestError extends Error {
    constructor(public code: string) {
      super(code);
    }
  },
}));
import { GuestError } from "@/lib/guestApi";
import { useGuestTrial } from "./useGuestTrial";
import example from "@/lib/guestExample.json";

const INFO: GuestInfo = { open: true, reason: "", minutes: 10, questions: [example.question] };
const PUSH = { say: "Faster by how much?", needsReply: true, trace: example.replies[0].trace };
const CLOSE = { say: "Okay.", needsReply: false, trace: [] };
const fail = (code: string) => new (GuestError as unknown as new (c: string) => Error)(code);

beforeEach(() => {
  sessionStorage.clear();
  api.info.mockReset().mockResolvedValue(INFO);
  api.reply.mockReset().mockResolvedValueOnce(PUSH).mockResolvedValue(CLOSE);
  api.verdict.mockReset().mockResolvedValue(example.verdict);
  api.plan.mockReset().mockResolvedValue(example.plan);
});
afterEach(() => vi.useRealTimers());

async function started() {
  const view = renderHook(() => useGuestTrial());
  await waitFor(() => expect(view.result.current.state.phase).toBe("pick"));
  act(() => view.result.current.pick("sde"));
  return view;
}
const send = (view: Awaited<ReturnType<typeof started>>, text: string) => act(() => view.result.current.send(text));

describe("useGuestTrial", () => {
  it("shows the pushback, then the verdict and the plan with no further action", async () => {
    const view = await started();
    send(view, "We made deploys faster.");
    expect(view.result.current.state.phase).toBe("thinking");
    await waitFor(() => expect(view.result.current.state.phase).toBe("answering"));
    expect(view.result.current.state.lines.map((l) => l.text)).toEqual(["We made deploys faster.", "Faster by how much?"]);
    send(view, "25 minutes to 6.");
    await waitFor(() => expect(view.result.current.state.phase).toBe("done"));
    const { state } = view.result.current;
    expect(state.verdict).toEqual(example.verdict);
    expect(state.plan).toEqual(example.plan);
    expect(state.trace.map((t) => t.agent)).toEqual(["Interviewer", "Evaluator", "Memory", "Planner"]);
    expect(api.reply.mock.calls.map(([c]) => c.turn)).toEqual([1, 2]);
    expect(new Set([...api.reply.mock.calls.map(([c]) => c.trialId), ...api.verdict.mock.calls[0], ...api.plan.mock.calls[0]]).size).toBe(1);
  });

  it("sends once when Send is pressed twice", async () => {
    const view = await started();
    act(() => {
      view.result.current.send("a");
      view.result.current.send("a");
    });
    await waitFor(() => expect(view.result.current.state.phase).toBe("answering"));
    expect(api.reply).toHaveBeenCalledTimes(1);
  });

  it("keeps asking for the same step while the server is busy, then gives up after 75 seconds", async () => {
    const view = await started();
    vi.useFakeTimers();
    api.reply.mockReset().mockRejectedValueOnce(fail("busy")).mockResolvedValueOnce(PUSH);
    send(view, "a");
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(view.result.current.state.phase).toBe("answering");
    expect(api.reply.mock.calls[0]).toEqual(api.reply.mock.calls[1]);
    api.reply.mockReset().mockRejectedValue(fail("busy"));
    send(view, "b");
    await act(() => vi.advanceTimersByTimeAsync(70_000));
    expect(view.result.current.state.phase).toBe("thinking");
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(view.result.current.state).toMatchObject({ phase: "error", error: "failed" });
  });

  it("retries a failed step with the same trial and turn, only when asked", async () => {
    const view = await started();
    api.reply.mockReset().mockRejectedValueOnce(fail("failed")).mockResolvedValue(PUSH);
    send(view, "a");
    await waitFor(() => expect(view.result.current.state.phase).toBe("error"));
    expect(api.reply).toHaveBeenCalledTimes(1);
    act(() => view.result.current.retry());
    await waitFor(() => expect(view.result.current.state.phase).toBe("answering"));
    expect(api.reply.mock.calls[0]).toEqual(api.reply.mock.calls[1]);
  });

  it("gives the text back after abuse or invalid input", async () => {
    const view = await started();
    api.reply.mockReset().mockRejectedValue(fail("conduct"));
    send(view, "rude");
    await waitFor(() => expect(view.result.current.state.error).toBe("conduct"));
    expect(view.result.current.state).toMatchObject({ phase: "answering", draft: "rude", lines: [] });
  });

  it.each(["daily_limit", "full_now", "visitor_limit", "unavailable"])("opens the recorded example on %s", async (reason) => {
    api.info.mockResolvedValue({ ...INFO, open: false, reason });
    const closed = renderHook(() => useGuestTrial());
    await waitFor(() => expect(closed.result.current.state).toMatchObject({ phase: "done", example: reason }));
    api.info.mockResolvedValue(INFO);
    sessionStorage.clear();
    const view = await started();
    api.reply.mockReset().mockRejectedValue(fail(reason));
    send(view, "a");
    await waitFor(() => expect(view.result.current.state.example).toBe(reason));
    expect(view.result.current.state.lines[0].text).toBe(example.answers[0]);
  });

  it("doesn't replace a running trial with the example when a later step can't reach the record", async () => {
    const view = await started();
    send(view, "a");
    await waitFor(() => expect(view.result.current.state.phase).toBe("answering"));
    api.reply.mockReset().mockRejectedValue(fail("unavailable"));
    send(view, "b");
    await waitFor(() => expect(view.result.current.state).toMatchObject({ phase: "error", error: "failed", example: "" }));
  });

  it("carries on after a refresh, even in the middle of the verdict", async () => {
    const view = await started();
    send(view, "a");
    await waitFor(() => expect(view.result.current.state.phase).toBe("answering"));
    api.verdict.mockReset().mockReturnValue(new Promise(() => {}));
    send(view, "b");
    await waitFor(() => expect(view.result.current.state.phase).toBe("judging"));
    view.unmount();
    api.verdict.mockReset().mockResolvedValue(example.verdict);
    const again = renderHook(() => useGuestTrial());
    expect(again.result.current.state.lines.map((l) => l.text)).toEqual(["a", PUSH.say, "b", "Okay."]);
    await waitFor(() => expect(again.result.current.state.phase).toBe("done"));
    expect(api.info).toHaveBeenCalledTimes(1);
  });

  it("stops accepting answers when the time runs out", async () => {
    const view = await started();
    vi.useFakeTimers();
    send(view, "a");
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(view.result.current.state.phase).toBe("answering");
    await act(() => vi.advanceTimersByTimeAsync(600_000));
    expect(view.result.current.state).toMatchObject({ phase: "error", error: "expired" });
  });

  it("starts over with a new trial id", async () => {
    const view = await started();
    const first = view.result.current.state.id;
    act(() => view.result.current.restart());
    await waitFor(() => expect(view.result.current.state.phase).toBe("pick"));
    expect(view.result.current.state.id).not.toBe(first);
    expect(view.result.current.state.lines).toEqual([]);
  });

  it("ignores saved data it can't read", async () => {
    sessionStorage.setItem("crucible.guest.v1", "{broken");
    const view = renderHook(() => useGuestTrial());
    await waitFor(() => expect(view.result.current.state.phase).toBe("pick"));
  });
});
