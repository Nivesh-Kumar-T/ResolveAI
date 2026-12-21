"use client";

import { useCallback, useEffect, useRef, useState } from "react";
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
export function apiPath(path: string) { return path.startsWith("/api/") ? path : "/api/backend/" + path; }
export const SESSION_CREDENTIAL = "browser-session";
export async function request(path: string, token = "", init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  if (token && token !== SESSION_CREDENTIAL) headers.set("Authorization", "Bearer " + token);
  const response = await fetch(apiPath(path), { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    let message = response.status === 401 ? "Authorization required. Open Credentials to connect." :
      response.status === 403 ? "Access denied or feature disabled." : "Request failed (" + response.status + ").";
    try { const data = await response.json(); if (typeof data.message === "string" && response.status !== 401) message = data.message; } catch {}
    throw new ApiError(response.status, message);
  }
  return response;
}
export async function json<T>(path: string, token = "", init: RequestInit = {}): Promise<T> {
  const response = await request(path, token, init);
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}
export function post(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}
export function useResource<T>(path: string | null, token = "", interval = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState(0);
  const [loading, setLoading] = useState(!!path);
  const [version, setVersion] = useState(0);
  const previous = useRef<{path:string|null;token:string}|null>(null);
  const refresh = useCallback(() => setVersion(v => v + 1), []);
  useEffect(() => {
    if (previous.current?.path !== path || previous.current?.token !== token) {
      setData(null); setError(""); setStatus(0); setLoading(!!path);
      previous.current = {path,token};
    }
    if (!path) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function load() {
      try {
        const value = await json<T>(path!, token, { signal: controller.signal });
        if (live) { setData(value); setError(""); setStatus(0); }
      } catch (cause) {
        if (live) { setError(cause instanceof Error ? cause.message : "Request failed."); setStatus(cause instanceof ApiError ? cause.status : 0); }
      } finally {
        if (live) {
          setLoading(false);
          if (interval) timer = setTimeout(load, interval);
        }
      }
    }
    void load();
    return () => { live = false; controller.abort(); clearTimeout(timer); };
  }, [path, token, interval, version]);
  return { data, error, status, loading, refresh };
}
export async function stream(path: string, token: string, init: RequestInit,
  onEvent: (event: string, payload: unknown, id?: string) => void) {
  const response = await request(path, token, init);
  if (!response.body) throw new Error("Streaming response unavailable.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let match: RegExpExecArray | null;
      while ((match = /\r?\n\r?\n/.exec(buffer))) {
        const lines = buffer.slice(0, match.index).split(/\r?\n/);
        buffer = buffer.slice(match.index + match[0].length);
        const event = lines.find(l => l.startsWith("event:"))?.slice(6).trim() ?? "message";
        const id = lines.find(l => l.startsWith("id:"))?.slice(3).trim();
        const data = lines.filter(l => l.startsWith("data:")).map(l => l.slice(5).trimStart()).join("\n");
        if (data) onEvent(event, JSON.parse(data), id);
      }
    }
  } finally { await reader.cancel().catch(() => {}); }
}
export function query(path: string, params: Record<string, string | number | boolean | null | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  return path + (search.size ? "?" + search.toString() : "");
}
