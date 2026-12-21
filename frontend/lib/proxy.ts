import "server-only";
import { dashboardMode } from "./server-config";

const uuid = "[0-9a-fA-F-]{36}";
const paths = [
  /^auth\/(login|logout|me)$/,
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
  if (path.startsWith("auth/")) return method === "GET" ? path === "auth/me" : method === "POST" && path !== "auth/me";
  if (method === "GET") return !readPosts.has(path);
  if (method === "POST") return readPosts.has(path) || writePosts.some((rule) => rule.test(path));
  return ["PUT", "DELETE"].includes(method) && new RegExp(`^documents/${uuid}$`).test(path);
}

export function browserSession(request: Request) {
  return request.headers.get("cookie")?.match(/(?:^|;\s*)(resolveai_session=[A-Za-z0-9_-]{43})(?:;|$)/)?.[1];
}

export async function forward(request: Request, target: URL, maxBytes = 20_000_000, session = false) {
  const headers = new Headers();
  for (const key of ["authorization", "content-type", "last-event-id"]) {
    const value = request.headers.get(key);
    if (value) headers.set(key, value);
  }
  if (session) {
    const cookie = browserSession(request);
    const origin = request.headers.get("origin");
    if (cookie) headers.set("cookie", cookie);
    if (origin) headers.set("origin", origin);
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
    if (session && target.pathname.startsWith("/api/v1/auth/")) {
      for (const cookie of upstream.headers.getSetCookie()) responseHeaders.append("set-cookie", cookie);
    }
    const retry = upstream.headers.get("retry-after");
    if (retry) responseHeaders.set("retry-after", retry);
    return new Response(upstream.status === 204 ? null : upstream.body, {
      status: upstream.status, headers: responseHeaders,
    });
  } catch {
    return Response.json({ message: "Backend service unavailable." }, { status: 503 });
  }
}

export async function proxy(request: Request, parts: string[], limit?: number) {
  const path = parts.join("/");
  if (!allowed(path, request.method)) return new Response("Endpoint unavailable", { status: 404 });
  if (dashboardMode().readOnly && request.method !== "GET" && !readPosts.has(path) && !path.startsWith("auth/")) {
    return new Response("Dashboard is read-only", { status: 403 });
  }
  const target = new URL("/api/v1/" + path, process.env.API_BASE_URL ?? "http://127.0.0.1:8000");
  target.search = new URL(request.url).search;
  return forward(request, target, limit ?? (/^documents(?:\/[^/]+)?$/.test(path) ? 20_000_000 : 64_000), true);
}
