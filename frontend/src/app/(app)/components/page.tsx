import type { Metadata } from "next";

import { ComponentsView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Components" };

export default function Page() {
  return <ComponentsView />;
}
