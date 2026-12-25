import { NextRequest, NextResponse } from "next/server";

type Context = { params: Promise<{ path: string[] }> };

async function forward(req: NextRequest, { params }: Context) {
  const base = process.env.BACKEND_API_URL;
  const fail = (detail: string, status: number) => NextResponse.json({ detail }, { status });
  if (!base) return fail("Set BACKEND_API_URL in frontend/.env.local", 500);
  const host = req.headers.get("host") ?? "";
  if (!/^(127\.0\.0\.1|localhost):3000$/.test(host)) return fail("Local dashboard only", 403);
  const method = req.method;
  if (method !== "GET" && req.headers.get("origin") !== "http://" + host)
    return fail("Invalid request origin", 403);
  const segments = (await params).path;
  if (!segments.every(s => /^[a-z][a-z0-9-]{0,49}$/.test(s))) return fail("Invalid path", 400);
  const path = segments.join("/");
  const key = method + " " + path;
  if (!/^(GET cluster\/status|POST deploy|GET applications\/[a-z0-9-]+\/logs|POST applications\/[a-z0-9-]+\/restart|PATCH applications\/[a-z0-9-]+\/scale|DELETE applications\/[a-z0-9-]+)$/.test(key))
    return fail("Unknown action", 404);
  try {
    const result = await fetch(base + "/" + path + (path.endsWith("/logs") ? "?lines=60" : ""), {
      method, cache: "no-store", redirect: "error",
      headers: { "Content-Type": "application/json" },
      body: path === "deploy" || method === "PATCH" ? await req.text() : undefined,
      signal: AbortSignal.timeout(path === "deploy" ? 900000 : 90000)
    });
    return NextResponse.json(await result.json(), {
      status: result.status, headers: { "Cache-Control": "no-store" }
    });
  } catch {
    return fail("Backend unavailable or request timed out. Refresh before retrying.", 502);
  }
}

export { forward as GET, forward as POST, forward as PATCH, forward as DELETE };
