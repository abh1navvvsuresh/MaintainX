import type { Metadata } from "next";

import { CopilotView } from "@/components/agents/copilot-view";

export const metadata: Metadata = { title: "Maintenance Copilot" };

export default function Page() {
  return <CopilotView />;
}
