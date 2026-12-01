import type { Metadata } from "next";

import { ExplainabilityView } from "@/components/intelligence/explainability-view";

export const metadata: Metadata = { title: "Explainability" };

export default function Page() {
  return <ExplainabilityView />;
}
