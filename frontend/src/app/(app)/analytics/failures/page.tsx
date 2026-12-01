import type { Metadata } from "next";

import { AnalyticsView } from "@/components/maintenance/analytics-view";

export const metadata: Metadata = { title: "Failure Analysis" };

export default function Page() {
  return <AnalyticsView section="failures" />;
}
