import type { Metadata } from "next";

import { DiagnosisView } from "@/components/agents/agents-view";

export const metadata: Metadata = { title: "Fault Diagnosis" };

export default function Page() {
  return <DiagnosisView />;
}
