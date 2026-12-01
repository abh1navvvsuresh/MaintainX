"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Bot, MessageSquarePlus, Send } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { RichText } from "@/components/common/rich-text";
import { PageHeader } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useApiQuery } from "@/hooks/use-api";
import { request } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { CopilotCitation, CopilotMessageItem } from "@/types/ops";

const SUGGESTIONS = [
  "Why is P-104 flagged?",
  "Which machines are at risk in the next 48 hours?",
  "How do I replace the bearing on a centrifugal pump?",
  "Show me similar historical failures for C-102",
  "Generate a maintenance work order for compressor C-102",
];

type Stream = { type: string; [key: string]: unknown };

async function* streamChat(message: string, conversationId: string | null): AsyncGenerator<Stream> {
  const response = await fetch("/api/v1/copilot/chat", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });
  if (!response.ok || !response.body) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.error?.message ?? `Request failed (${response.status})`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split("\n\n");
    buffer = events.pop() ?? "";
    for (const event of events) {
      const line = event.split("\n").find((l) => l.startsWith("data: "));
      if (line) yield JSON.parse(line.slice(6)) as Stream;
    }
  }
}

function Citations({ items, highlight }: { items: CopilotCitation[]; highlight: number | null }) {
  if (!items.length) return null;
  return (
    <div className="mt-3 space-y-1.5 border-t border-border pt-3">
      <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Sources</p>
      {items.map((c) => (
        <details key={c.n} id={`cite-${c.n}`} open={highlight === c.n} className={cn("rounded-md border px-2.5 py-1.5", highlight === c.n ? "border-primary/50" : "border-border")}>
          <summary className="cursor-pointer list-none text-xs">
            <span className="mr-2 inline-flex h-4 min-w-4 items-center justify-center rounded border border-primary/40 px-1 text-[10px] text-primary">{c.n}</span>
            {c.citation}
            {c.relevance != null && <span className="ml-2 text-muted-foreground">relevance {c.relevance.toFixed(2)}</span>}
          </summary>
          <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground">{c.excerpt}</p>
        </details>
      ))}
    </div>
  );
}

function MessageBubble({ message }: { message: CopilotMessageItem }) {
  const [highlight, setHighlight] = useState<number | null>(null);
  if (message.role === "user") {
    return <div className="ml-auto max-w-[80%] rounded-lg bg-primary/12 px-3.5 py-2 text-[13px]">{message.content}</div>;
  }
  return (
    <div className="flex gap-3">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-primary/30 bg-primary/10"><Bot className="size-4 text-primary" /></span>
      <div className="min-w-0 flex-1 rounded-lg border border-border bg-card px-3.5 py-2.5">
        {message.content ? <RichText text={message.content} onCite={setHighlight} /> : <p className="text-[13px] text-muted-foreground">Gathering evidence…</p>}
        {message.action && (
          <Link href={`/agents/${message.action.execution_id}`} className="mt-2 inline-flex items-center gap-1 text-xs text-primary hover:underline">
            Open investigation #{message.action.execution_id} <ArrowUpRight className="size-3" />
          </Link>
        )}
        <Citations items={message.citations ?? []} highlight={highlight} />
        {message.llm_mode && !message.pending && (
          <p className="mt-2 text-[10.5px] text-muted-foreground">{message.llm_mode === "demo" ? "Demo mode · no language model" : message.llm_mode}</p>
        )}
      </div>
    </div>
  );
}

export function CopilotView() {
  const queryClient = useQueryClient();
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<CopilotMessageItem[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const conversations = useApiQuery<{ conversation_id: string; title: string; updated_at: string; messages: number }[]>(
    ["copilot", "conversations"], "/copilot/conversations");

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const open = async (id: string) => {
    const rows = await request<CopilotMessageItem[]>(`/copilot/conversations/${id}`);
    setConversationId(id);
    setMessages(rows);
  };

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    setDraft("");
    setBusy(true);
    setMessages((m) => [...m, { role: "user", content: question }, { role: "assistant", content: "", pending: true }]);
    const update = (fn: (msg: CopilotMessageItem) => CopilotMessageItem) =>
      setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])]);
    try {
      for await (const event of streamChat(question, conversationId)) {
        if (event.type === "meta") {
          setConversationId(event.conversation_id as string);
          update((msg) => ({ ...msg, llm_mode: event.mode as string }));
        } else if (event.type === "delta") update((msg) => ({ ...msg, content: msg.content + (event.text as string) }));
        else if (event.type === "citations") update((msg) => ({ ...msg, citations: event.items as CopilotCitation[] }));
        else if (event.type === "action") {
          update((msg) => ({ ...msg, action: { execution_id: event.execution_id as number, machine: event.machine as string } }));
          queryClient.invalidateQueries({ queryKey: ["agents"] });
        } else if (event.type === "error") update((msg) => ({ ...msg, content: `${msg.content}\n\n_Error: ${event.message as string}_` }));
      }
    } catch (error) {
      update((msg) => ({ ...msg, content: `_${(error as Error).message}_` }));
    } finally {
      update((msg) => ({ ...msg, pending: false }));
      setBusy(false);
      queryClient.invalidateQueries({ queryKey: ["copilot", "conversations"] });
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    send(draft);
  };

  return (
    <>
      <PageHeader title="Maintenance Copilot" description="Questions answered from machine data, predictions, SHAP drivers, alerts, manuals and repair history, with sources." />
      <div className="grid gap-3 lg:grid-cols-[15rem_minmax(0,1fr)]">
        <aside className="surface-panel hidden h-[calc(100vh-12rem)] flex-col lg:flex">
          <div className="border-b border-border p-3">
            <Button size="sm" variant="outline" className="w-full" onClick={() => { setConversationId(null); setMessages([]); }}>
              <MessageSquarePlus /> New conversation
            </Button>
          </div>
          <ul className="flex-1 overflow-y-auto py-1 [scrollbar-width:thin]">
            {(conversations.data ?? []).map((c) => (
              <li key={c.conversation_id}>
                <button onClick={() => open(c.conversation_id)} className={cn("w-full px-3 py-2 text-left text-xs transition-colors hover:bg-muted/40", c.conversation_id === conversationId && "bg-muted/50")}>
                  <span className="line-clamp-2">{c.title}</span>
                  <span className="text-[10.5px] text-muted-foreground">{formatRelative(c.updated_at)} · {c.messages} messages</span>
                </button>
              </li>
            ))}
            {conversations.data?.length === 0 && <li className="px-3 py-2 text-xs text-muted-foreground">No conversations yet.</li>}
          </ul>
        </aside>
        <section className="surface-panel flex h-[calc(100vh-12rem)] min-h-[28rem] flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto p-4 [scrollbar-width:thin]">
            {messages.length === 0 ? (
              <div className="mx-auto flex h-full max-w-lg flex-col items-center justify-center text-center">
                <span className="flex size-10 items-center justify-center rounded-lg border border-primary/30 bg-primary/10"><Bot className="size-5 text-primary" /></span>
                <p className="mt-3 text-sm font-medium">Ask about a machine, a symptom or a procedure</p>
                <p className="mt-1 text-xs text-muted-foreground">Name a machine by its ID (for example P-104) to bring in its telemetry, predictions and alerts.</p>
                <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} onClick={() => send(s)} className="rounded border border-border px-2 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground">{s}</button>
                  ))}
                </div>
              </div>
            ) : messages.map((m, i) => <MessageBubble key={i} message={m} />)}
            <div ref={bottom} />
          </div>
          <form onSubmit={onSubmit} className="flex gap-2 border-t border-border p-3">
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); } }}
              placeholder="Ask a question… (Enter to send, Shift+Enter for a new line)"
              rows={2}
              maxLength={2000}
              className="min-h-0 resize-none text-[13px]"
              aria-label="Message"
            />
            <Button type="submit" disabled={busy || draft.trim().length < 2} className="self-end"><Send /> {busy ? "Answering…" : "Send"}</Button>
          </form>
        </section>
      </div>
      <p className="text-[11px] text-muted-foreground">Answers are grounded in stored data; predictions are model estimates, and every source is listed under the answer.</p>
    </>
  );
}
