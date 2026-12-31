import { afterEach, expect, it, vi } from "vitest";
import { transfer } from "./transfer";

afterEach(() => vi.unstubAllGlobals());
const project = "https://example.supabase.co";
const path =
  "/storage/v1/object/upload/sign/ledgerflow-documents/a/b?token=test";
it("writes only to the signed project path without sharing the session", async () => {
  const send = vi.fn().mockResolvedValue(new Response());
  vi.stubGlobal("fetch", send);
  const file = new File(["sample"], "sample.pdf", { type: "application/pdf" });
  await transfer(project + path, file, project);
  expect(send).toHaveBeenCalledWith(
    new URL(project + path),
    expect.objectContaining({
      method: "PUT",
      body: file,
      credentials: "omit",
      redirect: "error",
      headers: { "Content-Type": "application/pdf", "x-upsert": "false" },
    }),
  );
});
it("refuses to send files to a different project", async () => {
  const send = vi.fn();
  vi.stubGlobal("fetch", send);
  await expect(
    transfer("https://other.invalid" + path, new File([], "a.pdf"), project),
  ).rejects.toThrow();
  expect(send).not.toHaveBeenCalled();
});
