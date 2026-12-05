import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, errorMessage, formatBytes, isActive, type Job } from "./api";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown) {
  const fn = vi.fn(async () => new Response(status === 204 ? null : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("api client", () => {
  it("sends the CSRF header and JSON body on login", async () => {
    const fn = stubFetch(200, { email: "a@b.co" });
    await api.login("a@b.co", "pw");
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect((init.headers as Record<string, string>)["X-Requested-With"]).toBe("loomform");
    expect(JSON.parse(init.body as string)).toEqual({ email: "a@b.co", password: "pw" });
    expect(init.credentials).toBe("same-origin");
  });

  it("sends multipart for uploads without forcing a content type", async () => {
    const fn = stubFetch(201, { id: "1" });
    await api.createJob({ file: new File(["x"], "a.png", { type: "image/png" }), seed: 3 });
    const [, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
    expect((init.body as FormData).get("seed")).toBe("3");
  });

  it("turns server errors into ApiError with the server message", async () => {
    stubFetch(429, { detail: "Daily job limit reached (20)." });
    await expect(api.jobs()).rejects.toMatchObject({ status: 429, message: "Daily job limit reached (20)." });
    await expect(api.jobs()).rejects.toBeInstanceOf(ApiError);
  });

  it("handles 204", async () => {
    stubFetch(204, null);
    await expect(api.remove("x")).resolves.toBeUndefined();
  });
});

describe("helpers", () => {
  it("formats validation errors", () => {
    expect(errorMessage({ detail: [{ msg: "bad email" }] }, 422)).toBe("bad email");
    expect(errorMessage(null, 500)).toBe("Request failed (500).");
  });
  it("knows active jobs", () => {
    expect(isActive({ status: "queued" } as Job)).toBe(true);
    expect(isActive({ status: "succeeded" } as Job)).toBe(false);
  });
  it("formats bytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1048576)).toBe("5.0 MB");
  });
});

describe("backend choice", () => {
  it("sends the chosen backend", async () => {
    const fn = stubFetch(201, { id: "1" });
    await api.createJob({ file: new File(["x"], "a.png"), backend: "trellis2" });
    const [, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.body as FormData).get("backend")).toBe("trellis2");
  });
  it("knows which backends need a picture", async () => {
    const { imageOnly } = await import("./api");
    const me = { backend_info: { fake: { accepts_text: true }, trellis2: { accepts_text: false } } } as never;
    expect(imageOnly(me, "trellis2")).toBe(true);
    expect(imageOnly(me, "fake")).toBe(false);
    expect(imageOnly(me, "unknown")).toBe(false);
  });
});
