export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const reader = request.body?.getReader();
  if (!reader) return new Response("Missing query", { status: 400 });
  const decoder = new TextDecoder();
  let body = "";
  let bytes = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    bytes += value.byteLength;
    if (bytes > 8192) {
      await reader.cancel();
      return new Response("Query too large", { status: 413 });
    }
    body += decoder.decode(value, { stream: true });
  }
  body += decoder.decode();
  const base = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
  const headers = new Headers({ "Content-Type": "application/json" });
  const authorization = request.headers.get("authorization");
  if (authorization) headers.set("Authorization", authorization);
  try {
    const upstream = await fetch(new URL("/api/v1/rag/chat/stream", base), {
      method: "POST",
      headers,
      body,
      cache: "no-store",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(240_000)]),
    });
    if (!upstream.ok || !upstream.body) {
      return new Response("Knowledge service unavailable", { status: upstream.status || 503 });
    }
    return new Response(upstream.body, {
      headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-store", "X-Accel-Buffering": "no" },
    });
  } catch {
    return new Response("Knowledge service unavailable", { status: 503 });
  }
}
