import type { Metadata } from "next";

import { RepairsView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Repair History" };

export default function Page() {
  return <RepairsView />;
}
