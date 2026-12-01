import type { Metadata } from "next";

import { AlertsView } from "@/components/agents/alerts-view";

export const metadata: Metadata = { title: "Alert Inbox" };

export default function Page() {
  return <AlertsView />;
}
