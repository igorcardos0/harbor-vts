import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, setToken } from "./apiClient";

const stub = (response: Response) =>
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => response),
  );

describe("api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
  });

  it("returns the JSON body", async () => {
    stub(new Response(JSON.stringify({ a: 1 }), { status: 200 }));
    expect(await api("/x")).toEqual({ a: 1 });
  });

  it("treats 204 No Content as success instead of failing to parse an empty body", async () => {
    stub(new Response(null, { status: 204 }));
    await expect(api("/zones/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("sends the bearer token", async () => {
    setToken("abc");
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await api("/x");
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer abc");
  });

  it("turns a problem document into an ApiError with its detail", async () => {
    stub(
      new Response(JSON.stringify({ title: "Forbidden", detail: "Admin role required." }), {
        status: 403,
      }),
    );
    await expect(api("/zones")).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      message: "Admin role required.",
    });
  });

  it("explains a network failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Promise.reject(new TypeError("fail"))),
    );
    await expect(api("/x")).rejects.toBeInstanceOf(ApiError);
  });
});
