import "server-only";
import { dashboardMode } from "./server-config";

const uuid = "[0-9a-fA-F-]{36}";
const paths = [
  /^dashboard\/(overview|topology)$/, /^detector\/status$/, /^anomalies$/, /^incidents$/,
  new RegExp(`^incidents/${uuid}(?:/(?:topology|report(?:/export)?|audit|investigations|reviews|history-index))?$`),
  new RegExp(`^investigations/${uuid}(?:/(?:events|checkpoints|resume|cancel))?$`),
  /^telemetry\/(logs|metrics|traces|stats)$/, /^telemetry\/(logs|metrics|traces)\/[a-f0-9]{64}$/,
  /^documents$/, new RegExp(`^documents/${uuid}(?:/(?:versions|chunks))?$`),
  new RegExp(`^document-jobs/${uuid}$`), /^rag\/(retrieve|chat\/stream)$/,
  new RegExp(`^rag/chunks/${uuid}$`),
];
const readPosts = new Set(["rag/retrieve", "rag/chat/stream"]);
const writePosts = [/^documents$/, /\/investigations$/, /\/reviews$/, /\/history-index$/, /\/(resume|cancel)$/];

export function allowed(path: string, method: string) {
  if (!paths.some((rule) => rule.test(path))) return false;
  if (method === "GET") return !readPosts.has(path);
  if (method === "POST") return readPosts.has(path) || writePosts.some((rule) => rule.test(path));
  return ["PUT", "DELETE"].includes(method) && new RegExp(`^documents/${uuid}$`).test(path);
}

export async function forward(request: Request, target: URL, maxBytes = 20_000_000) {
  const headers = new Headers();
  for (const key of ["authorization", "content-type", "last-event-id"]) {
    const value = request.headers.get(key);
    if (value) headers.set(key, value);
  }
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.body) {
    const reader = request.body.getReader();
    const parts: Uint8Array[] = [];
    let size = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        return new Response("Request exceeds size limit", { status: 413 });
      }
      parts.push(value);
    }
    body = new Uint8Array(size);
    let offset = 0;
    for (const part of parts) { body.set(part, offset); offset += part.byteLength; }
  }
  try {
    const upstream = await fetch(target, {
      method: request.method, headers, body, cache: "no-store", redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(240_000)]),
    });
    const responseHeaders = new Headers({ "Cache-Control": "no-store", "X-Accel-Buffering": "no" });
    for (const key of ["content-type", "content-disposition"]) {
      const value = upstream.headers.get(key);
      if (value) responseHeaders.set(key, value);
    }
    return new Response(upstream.status === 204 ? null : upstream.body, {
      status: upstream.status, headers: responseHeaders,
    });
  } catch {
    return Response.json({ message: "Backend service unavailable." }, { status: 503 });
  }
}

export async function proxy(request: Request, parts: string[]) {
  const path = parts.join("/");
  if (!allowed(path, request.method)) return new Response("Endpoint unavailable", { status: 404 });
  if (dashboardMode().readOnly && request.method !== "GET" && !readPosts.has(path)) {
    return new Response("Dashboard is read-only", { status: 403 });
  }
  const target = new URL("/api/v1/" + path, process.env.API_BASE_URL ?? "http://127.0.0.1:8000");
  target.search = new URL(request.url).search;
  return forward(request, target, /^documents(?:\/[^/]+)?$/.test(path) ? 20_000_000 : 64_000);
}
