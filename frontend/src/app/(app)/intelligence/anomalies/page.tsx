import type { Metadata } from "next";

import { AnomaliesView } from "@/components/intelligence/risk-views";

export const metadata: Metadata = { title: "Anomaly Detection" };

export default function Page() {
  return <AnomaliesView />;
}
