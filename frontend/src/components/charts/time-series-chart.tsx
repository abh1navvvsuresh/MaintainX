"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatDateTime, formatTime } from "@/lib/format";

export interface TimePoint {
  ts: number; // epoch ms
  value: number | null;
}

interface Props {
  data: TimePoint[];
  label: string;
  unit: string;
  color?: string;
  height?: number;
  digits?: number;
  /** Show dates as well as times on the x axis (ranges longer than a day). */
  showDate?: boolean;
  /** Label the x axis to the second (live streams). */
  seconds?: boolean;
}

function ChartTooltip({
  active,
  payload,
  label,
  unit,
  digits,
}: {
  active?: boolean;
  payload?: readonly { payload?: unknown }[];
  label: string;
  unit: string;
  digits: number;
}) {
  const point = payload?.[0]?.payload as TimePoint | undefined;
  if (!active || !point || point.value == null) return null;
  return (
    <div className="rounded-md border border-border bg-popover px-2.5 py-1.5 text-xs shadow-lg">
      <p className="text-muted-foreground">{formatDateTime(new Date(point.ts).toISOString())}</p>
      <p className="mt-0.5 font-medium tabular">
        {point.value.toFixed(digits)} <span className="font-normal text-muted-foreground">{unit}</span>
        <span className="ml-2 font-normal text-muted-foreground">{label}</span>
      </p>
    </div>
  );
}

/** Single-series time chart: 2px line, faint area wash, crosshair tooltip. */
export function TimeSeriesChart({
  data,
  label,
  unit,
  color = "var(--chart-1)",
  height = 220,
  digits = 1,
  showDate = false,
  seconds = false,
}: Props) {
  const gradientId = `fill-${label.replace(/\W/g, "")}`;
  return (
    <div style={{ height }} role="img" aria-label={`${label} over time`}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.22} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
          <XAxis
            dataKey="ts"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(ts: number) => {
              const iso = new Date(ts).toISOString();
              if (seconds) return new Date(ts).toLocaleTimeString("en-GB");
              return showDate ? formatDateTime(iso) : formatTime(iso);
            }}
            tick={{ fill: "var(--chart-axis)", fontSize: 11 }}
            tickLine={false}
            axisLine={{ stroke: "var(--chart-grid)" }}
            minTickGap={48}
          />
          <YAxis
            width={44}
            domain={["auto", "auto"]}
            tick={{ fill: "var(--chart-axis)", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            tickFormatter={(value: number) =>
              Math.abs(value) >= 1000 ? `${(value / 1000).toFixed(1)}k` : String(Number(value.toFixed(digits)))
            }
          />
          <Tooltip
            cursor={{ stroke: "var(--chart-axis)", strokeWidth: 1, strokeDasharray: "3 3" }}
            content={({ active, payload }) => (
              <ChartTooltip active={active} payload={payload} label={label} unit={unit} digits={digits} />
            )}
            isAnimationActive={false}
          />
          <Area
            type="monotone"
            dataKey="value"
            stroke={color}
            strokeWidth={2}
            fill={`url(#${gradientId})`}
            dot={false}
            activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }}
            connectNulls={false}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
