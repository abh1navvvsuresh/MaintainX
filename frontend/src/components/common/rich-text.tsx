import { Fragment, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Inline formatting: **bold**, _italic_ and [n] citation markers. No HTML is ever
 *  injected; everything renders as React text nodes. */
function inline(text: string, onCite?: (n: number) => void): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|_[^_]+_|\[\d+\])/g);
  return parts.map((part, i) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={i} className="font-semibold text-foreground">{part.slice(2, -2)}</strong>;
    if (/^_[^_]+_$/.test(part)) return <em key={i} className="text-muted-foreground">{part.slice(1, -1)}</em>;
    const cite = part.match(/^\[(\d+)\]$/);
    if (cite) {
      const n = Number(cite[1]);
      return (
        <button
          key={i}
          type="button"
          onClick={() => onCite?.(n)}
          className="mx-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded border border-primary/40 px-1 align-text-top text-[10px] font-medium tabular text-primary hover:bg-primary/10"
          aria-label={`Source ${n}`}
        >
          {n}
        </button>
      );
    }
    return <Fragment key={i}>{part}</Fragment>;
  });
}

/** Paragraphs and "- " bullet lists from plain text. */
export function RichText({ text, onCite, className }: { text: string; onCite?: (n: number) => void; className?: string }) {
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  const flush = () => {
    if (bullets.length) {
      blocks.push(
        <ul key={`ul-${blocks.length}`} className="my-1.5 list-disc space-y-1 pl-5 marker:text-muted-foreground/60">
          {bullets.map((b, i) => <li key={i}>{inline(b, onCite)}</li>)}
        </ul>,
      );
      bullets = [];
    }
  };
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-•*]\s+(.*)$/);
    if (bullet) {
      bullets.push(bullet[1]);
      continue;
    }
    flush();
    if (line.trim()) blocks.push(<p key={`p-${blocks.length}`} className="my-1.5">{inline(line, onCite)}</p>);
  }
  flush();
  return <div className={cn("text-[13px] leading-relaxed text-foreground/90", className)}>{blocks}</div>;
}
