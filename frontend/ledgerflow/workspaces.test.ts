import { afterEach, expect, it, vi } from "vitest";
import { loadWorkspace } from "./workspaces";
const signal = new AbortController().signal;
afterEach(() => {
  vi.unstubAllGlobals();
});
it("requests only own memberships through the v2 API", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch", fetch);
  expect(await loadWorkspace("test", undefined, signal)).toEqual([]);
  expect(fetch).toHaveBeenCalledWith(
    "/api/v2/me/workspaces",
    expect.objectContaining({
      headers: { Authorization: "Bearer test" },
      cache: "no-store",
      redirect: "error",
    }),
  );
});
it.each([401, 403, 404, 500])("fails closed on %i", async (status) => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(null, { status })),
  );
  await expect(loadWorkspace("test", undefined, signal)).rejects.toThrow();
});
it("rejects unexpected paths before attaching a token", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  await expect(loadWorkspace("test", "../members", signal)).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});
