"use client";

import { useRef, useState, type FormEvent } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

type Citation = {
  chunk_id: string;
  source_key: string;
  source_url: string | null;
  filename: string;
  heading: string | null;
  page: number | null;
  version: number;
};
type Answer = {
  answer: string;
  citations: Citation[];
  evidence_excerpts: { chunk_id: string; excerpt: string }[];
  limitations: string[];
  provider: string;
  abstained: boolean;
};

const inputStyle = "w-full rounded-md border border-border bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-ring";

export default function KnowledgePage() {
  const [query, setQuery] = useState("");
  const [strategy, setStrategy] = useState("v4");
  const [service, setService] = useState("");
  const [documentType, setDocumentType] = useState("");
  const [topK, setTopK] = useState(5);
  const [parents, setParents] = useState(false);
  const [token, setToken] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [partial, setPartial] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !query.trim()) return;
    const active = new AbortController();
    controller.current = active;
    setBusy(true);
    setAnswer(null);
    setPartial("");
    setError("");
    let completed = false;
    try {
      const response = await fetch("/api/knowledge/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
        body: JSON.stringify({
          query, strategy, top_k: topK, service_name: service || null,
          document_type: documentType || null, parent_child: parents,
        }),
        signal: active.signal,
      });
      if (!response.ok || !response.body) {
        throw new Error(response.status === 401 ? "Enter your operator token." : "Knowledge service is unavailable.");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const name = frame.split("\n").find((line) => line.startsWith("event: "))?.slice(7);
          const data = frame.split("\n").find((line) => line.startsWith("data: "))?.slice(6);
          if (data && name === "delta") setPartial((current) => current + JSON.parse(data).text);
          if (data && name === "final") {
            setAnswer(JSON.parse(data) as Answer);
            completed = true;
          }
          if (data && name === "error") throw new Error(JSON.parse(data).message);
          boundary = buffer.indexOf("\n\n");
        }
      }
      if (!completed) throw new Error("The response ended before verification completed.");
    } catch (cause) {
      setPartial("");
      setAnswer(null);
      setError(active.signal.aborted ? "Request cancelled." : cause instanceof Error ? cause.message : "Request failed.");
    } finally {
      setBusy(false);
      controller.current = null;
    }
  }

  return (
    <div className="space-y-7">
      <header>
        <h1 className="text-4xl font-bold tracking-tight">Knowledge chat</h1>
        <p className="mt-2 text-muted-foreground">Ask questions about indexed runbooks and incident documentation.</p>
      </header>
      <Card className="p-5 sm:p-6">
        <form onSubmit={submit} className="space-y-4">
          <label className="block text-sm font-medium">Question
            <textarea className={inputStyle + " mt-1 min-h-28 resize-y"} value={query}
              onChange={(event) => setQuery(event.target.value)} maxLength={1000} required
              placeholder="How do I investigate a payment timeout?" />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm font-medium">Retrieval strategy
              <select className={inputStyle + " mt-1"} value={strategy} onChange={(event) => setStrategy(event.target.value)}>
                <option value="v1">V1 · Vector</option><option value="v2">V2 · Keyword</option>
                <option value="v3">V3 · Hybrid</option><option value="v4">V4 · Reranked hybrid</option>
              </select>
            </label>
            <label className="text-sm font-medium">Top results
              <input className={inputStyle + " mt-1"} type="number" min={1} max={20} value={topK}
                onChange={(event) => setTopK(Number(event.target.value))} required />
            </label>
            <label className="text-sm font-medium">Service
              <input className={inputStyle + " mt-1"} value={service} onChange={(event) => setService(event.target.value)}
                placeholder="All services" maxLength={128} />
            </label>
            <label className="text-sm font-medium">Document type
              <select className={inputStyle + " mt-1"} value={documentType} onChange={(event) => setDocumentType(event.target.value)}>
                <option value="">All documents</option><option value="runbook">Runbook</option>
                <option value="incident">Incident</option><option value="documentation">Documentation</option>
                <option value="other">Other</option>
              </select>
            </label>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={parents} onChange={(event) => setParents(event.target.checked)} />
            Include neighboring context from the source section
          </label>
          <label className="block text-sm font-medium">Operator token (if configured)
            <input className={inputStyle + " mt-1"} type="password" autoComplete="off" value={token}
              onChange={(event) => setToken(event.target.value)} />
          </label>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy || query.trim().length < 2}>{busy ? "Retrieving…" : "Ask"}</Button>
            {busy && <Button type="button" variant="outline" onClick={() => controller.current?.abort()}>Cancel</Button>}
          </div>
        </form>
      </Card>
      {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      <Card className="space-y-5 p-5 sm:p-6" aria-live="polite">
        <h2 className="text-xl font-semibold">Answer</h2>
        <p className="whitespace-pre-wrap text-sm leading-relaxed">{answer?.answer || partial || (busy ? "Retrieving and verifying evidence…" : "Your verified answer will appear here.")}</p>
        {answer && <>
          <p className="text-xs text-muted-foreground">Provider: {answer.provider}</p>
          {answer.citations.length > 0 && <section className="space-y-3">
            <h3 className="font-semibold">Evidence and citations</h3>
            {answer.citations.map((citation) => <article key={citation.chunk_id} className="rounded-md border border-border p-3 text-sm">
              <p className="font-medium">{citation.filename} · v{citation.version}{citation.heading ? " · " + citation.heading : ""}{citation.page ? " · page " + citation.page : ""}</p>
              <p className="mt-1 break-all text-xs text-muted-foreground">{citation.chunk_id}</p>
              {answer.evidence_excerpts.filter((item) => item.chunk_id === citation.chunk_id).map((item, index) =>
                <blockquote key={index} className="mt-2 whitespace-pre-wrap border-l-2 border-border pl-3">
                  {item.excerpt}
                </blockquote>
              )}
            </article>)}
          </section>}
          {answer.limitations.length > 0 && <section className="space-y-1">
            <h3 className="font-semibold">Limitations</h3>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{answer.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
          </section>}
        </>}
      </Card>
    </div>
  );
}
