import type { Metadata } from "next";

import { ModelConfigView } from "@/components/admin/admin-views";

export const metadata: Metadata = { title: "Model Configuration" };

export default function Page() {
  return <ModelConfigView />;
}
