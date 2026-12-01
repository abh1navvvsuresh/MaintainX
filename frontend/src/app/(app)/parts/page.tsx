import type { Metadata } from "next";

import { PartsView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Spare Parts Inventory" };

export default function Page() {
  return <PartsView />;
}
