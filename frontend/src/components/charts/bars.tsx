import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { CountItem } from "@/types/api";

/** Ranked horizontal bars for a single measure: one hue, value labelled on every row. */
export function RankedBars({ items, color = "var(--chart-1)" }: { items: CountItem[]; color?: string }) {
  const max = Math.max(1, ...items.map((item) => item.count));
  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li key={item.key} className="grid grid-cols-[minmax(0,9.5rem)_1fr_2rem] items-center gap-3 text-[13px]">
          <span className="truncate text-muted-foreground">{item.label}</span>
          <span className="h-2 rounded-sm bg-muted/60">
            <span
              className="block h-full rounded-sm"
              style={{ width: `${(item.count / max) * 100}%`, background: color }}
            />
          </span>
          <span className="text-right font-medium tabular">{item.count}</span>
        </li>
      ))}
    </ul>
  );
}

/** One segmented bar showing parts of a whole, with a legend that carries the numbers. */
export function SegmentedBar({
  items,
  colorFor,
}: {
  items: CountItem[];
  colorFor: (key: string) => string;
}) {
  const total = items.reduce((sum, item) => sum + item.count, 0);
  if (!total) return null;
  return (
    <div>
      <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-sm">
        {items.map((item) => (
          <Tooltip key={item.key}>
            <TooltipTrigger asChild>
              <span
                className="h-full min-w-1 first:rounded-l-sm last:rounded-r-sm"
                style={{ width: `${(item.count / total) * 100}%`, background: colorFor(item.key) }}
              />
            </TooltipTrigger>
            <TooltipContent>
              {item.label}: {item.count} ({Math.round((item.count / total) * 100)}%)
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
      <ul className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5">
        {items.map((item) => (
          <li key={item.key} className="flex items-center gap-2 text-[13px]">
            <span className="size-2 shrink-0 rounded-[2px]" style={{ background: colorFor(item.key) }} />
            <span className="truncate text-muted-foreground">{item.label}</span>
            <span className="ml-auto font-medium tabular">{item.count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
