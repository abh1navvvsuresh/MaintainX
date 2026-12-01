import type { Metadata } from "next";

import { AssetsView } from "@/components/maintenance/operations-views";

export const metadata: Metadata = { title: "Asset Registry" };

export default function Page() {
  return <AssetsView />;
}
