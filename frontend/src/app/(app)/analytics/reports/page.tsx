import type { Metadata } from "next";

import { AnalyticsView } from "@/components/maintenance/analytics-view";

export const metadata: Metadata = { title: "Operational Reports" };

export default function Page() {
  return <AnalyticsView section="reports" />;
}
