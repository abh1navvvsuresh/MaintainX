"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import type { LiveAlert, LiveReading, TelemetryMessage } from "@/types/api";

const MAX_POINTS = 240;
const MAX_EVENTS = 40;

export interface LivePoint extends LiveReading {
  ts: number;
}

export type ConnectionState = "connecting" | "open" | "closed";

function socketUrl(ticket: string): string {
  const base =
    process.env.NEXT_PUBLIC_WS_URL ??
    `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.hostname}:8000`;
  return `${base}/api/v1/telemetry/ws?ticket=${encodeURIComponent(ticket)}`;
}

/**
 * Live telemetry feed. Keeps a rolling buffer per machine in a ref (so a tick does not
 * copy every series) and bumps `version` once per tick to re-render subscribers.
 */
export function useTelemetrySocket() {
  const queryClient = useQueryClient();
  const buffers = useRef(new Map<string, LivePoint[]>());
  const [version, setVersion] = useState(0);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [events, setEvents] = useState<(LiveAlert & { ts: number })[]>([]);
  const [lastTick, setLastTick] = useState<number | null>(null);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;
    let disposed = false;

    const connect = async () => {
      setConnection("connecting");
      try {
        const { ticket } = await api.wsTicket();
        if (disposed) return;
        socket = new WebSocket(socketUrl(ticket));
      } catch {
        schedule();
        return;
      }
      socket.onopen = () => {
        attempts = 0;
        setConnection("open");
      };
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data) as TelemetryMessage;
        if (message.type === "reset") {
          buffers.current.clear();
          setEvents([]);
          setLastTick(null);
          setVersion((v) => v + 1);
          queryClient.invalidateQueries({ queryKey: ["telemetry", "simulator"] });
          return;
        }
        if (message.type !== "tick") return;
        const ts = new Date(message.ts).getTime();
        for (const reading of message.readings) {
          const series = buffers.current.get(reading.code) ?? [];
          series.push({ ...reading, ts });
          if (series.length > MAX_POINTS) series.splice(0, series.length - MAX_POINTS);
          buffers.current.set(reading.code, series);
        }
        if (message.alerts.length) {
          setEvents((previous) => [...message.alerts.map((a) => ({ ...a, ts })).reverse(), ...previous].slice(0, MAX_EVENTS));
          // New alerts change counts shown elsewhere (notification bell, dashboard).
          queryClient.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        }
        setLastTick(message.tick);
        setVersion((v) => v + 1);
      };
      socket.onclose = () => {
        if (disposed) return;
        setConnection("closed");
        schedule();
      };
    };

    const schedule = () => {
      if (disposed) return;
      setConnection("closed");
      attempts += 1;
      retry = setTimeout(connect, Math.min(15000, 1000 * 2 ** Math.min(attempts, 4)));
    };

    connect();
    return () => {
      disposed = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [queryClient]);

  return { buffers, version, connection, events, lastTick };
}
