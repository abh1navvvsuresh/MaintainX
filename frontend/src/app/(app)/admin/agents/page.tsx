import type { Metadata } from "next";

import { AgentConfigView } from "@/components/admin/admin-views";

export const metadata: Metadata = { title: "Agent Configuration" };

export default function Page() {
  return <AgentConfigView />;
}
