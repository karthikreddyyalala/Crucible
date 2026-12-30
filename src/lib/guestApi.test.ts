import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ USE_MOCK: false, apiUrl: (p: string) => `https://api.test${p}` }));
import { guestApi, GuestError } from "./guestApi";

const respond = (status: number, body: unknown) => {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};
const input = { trialId: "t", roleKey: "sde", turn: 1, text: "hi" };
const codeOf = async (p: Promise<unknown>) => {
  const e = await p.then(() => null, (err: unknown) => err);
  return e instanceof GuestError ? e.code : e;
};

afterEach(() => vi.unstubAllGlobals());

describe("guestApi", () => {
  it("sends only the trial, role, turn and text, with no login", async () => {
    const fetchMock = respond(200, { say: "Why?", needsReply: true, trace: [] });
    expect((await guestApi.reply(input)).say).toBe("Why?");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://api.test/api/guest/reply");
    expect(init?.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(String(init?.body))).toEqual(input);
  });

  it("passes on the server's own error code", async () => {
    respond(503, { detail: { code: "failed", message: "Marcus hit a snag." } });
    expect(await codeOf(guestApi.verdict("t"))).toBe("failed");
    respond(429, { detail: { code: "full_now", message: "" } });
    expect(await codeOf(guestApi.reply(input))).toBe("full_now");
  });

  it("treats a gateway timeout or a lost connection as still working", async () => {
    respond(503, { message: "Service Unavailable" });
    expect(await codeOf(guestApi.verdict("t"))).toBe("busy");
    respond(429, { message: "Too Many Requests" });
    expect(await codeOf(guestApi.verdict("t"))).toBe("busy");
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    expect(await codeOf(guestApi.plan("t"))).toBe("busy");
  });

  it("treats any other rejected request as failed, and bad input as invalid", async () => {
    respond(422, { detail: [{ msg: "bad" }] });
    expect(await codeOf(guestApi.reply(input))).toBe("invalid");
    respond(404, { message: "Not Found" });
    expect(await codeOf(guestApi.info())).toBe("failed");
  });
});
