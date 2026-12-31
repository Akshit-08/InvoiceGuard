export async function transfer(url: string, file: File, project: string) {
  const target = new URL(url);
  if (
    target.origin !== project ||
    !target.pathname.startsWith(
      "/storage/v1/object/upload/sign/ledgerflow-documents/",
    ) ||
    !target.searchParams.has("token")
  )
    throw new Error("Unexpected storage address.");
  const response = await fetch(target, {
    method: "PUT",
    headers: { "Content-Type": file.type, "x-upsert": "false" },
    body: file,
    credentials: "omit",
    redirect: "error",
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(90000),
  });
  if (!response.ok)
    throw new Error(
      "Transfer failed. If already uploaded, select Finish upload.",
    );
}
