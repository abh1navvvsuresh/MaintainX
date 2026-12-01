import type { Metadata } from "next";

import { FailurePredictionsView } from "@/components/intelligence/risk-views";

export const metadata: Metadata = { title: "Failure Predictions" };

export default function Page() {
  return <FailurePredictionsView />;
}
