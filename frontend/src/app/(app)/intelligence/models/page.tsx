import type { Metadata } from "next";

import { ModelsView } from "@/components/intelligence/models-view";

export const metadata: Metadata = { title: "Model Performance" };

export default function Page() {
  return <ModelsView />;
}
