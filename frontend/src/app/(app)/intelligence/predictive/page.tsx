import type { Metadata } from "next";

import { PredictiveAnalyticsView } from "@/components/intelligence/risk-views";

export const metadata: Metadata = { title: "Predictive Analytics" };

export default function Page() {
  return <PredictiveAnalyticsView />;
}
