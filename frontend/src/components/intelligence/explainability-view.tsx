"use client";

import { useQuery } from "@tanstack/react-query";

import { ErrorState, PageHeader, Panel } from "@/components/common/states";
import { BenchmarkNote, MachineLink, NoModels, ShapBars } from "@/components/intelligence/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";

export function ExplainabilityView() {
  const global = useQuery({ queryKey: ["ml", "global-importance"], queryFn: ({ signal }) => api.globalImportance(signal) });
  const local = useQuery({ queryKey: ["ml", "explanations"], queryFn: ({ signal }) => api.explanations(signal) });

  const importance = global.data;
  const max = Math.max(0.001, ...(importance?.features.map((f) => f.mean_abs_shap) ?? []));

  return (
    <>
      <PageHeader title="Explainability" description="Which sensor features drive the remaining-life model, overall and for each machine's latest prediction." />
      {global.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : global.error ? (
        <div className="surface-panel"><ErrorState error={global.error} onRetry={() => global.refetch()} /></div>
      ) : !importance ? (
        <div className="surface-panel"><NoModels what="SHAP explanations" /></div>
      ) : (
        <>
          <BenchmarkNote>
            SHAP values are computed exactly with TreeSHAP ({importance.method}) for {importance.model_name}{" "}
            {importance.model_version}. They explain the model&apos;s behaviour, not the physical cause of a fault.
          </BenchmarkNote>
          <div className="grid gap-3 xl:grid-cols-5">
            <Panel
              className="xl:col-span-2"
              title="Global feature importance"
              description={`Mean absolute SHAP value over ${importance.rows.toLocaleString()} validation cycles · cycles of RUL`}
            >
              <ul className="space-y-2">
                {importance.features.map((feature) => (
                  <li key={feature.feature} className="grid grid-cols-[minmax(0,1fr)_6rem_2.5rem] items-center gap-3 text-xs">
                    <span className="truncate text-muted-foreground" title={feature.feature}>{feature.label}</span>
                    <span className="h-2 rounded-sm bg-muted/60">
                      <span className="block h-full rounded-sm" style={{ width: `${(feature.mean_abs_shap / max) * 100}%`, background: "var(--chart-1)" }} />
                    </span>
                    <span className="text-right font-medium tabular">{feature.mean_abs_shap.toFixed(1)}</span>
                  </li>
                ))}
              </ul>
            </Panel>
            <div className="space-y-3 xl:col-span-3">
              {local.isPending ? (
                <Skeleton className="h-64 w-full" />
              ) : local.error ? (
                <div className="surface-panel"><ErrorState error={local.error} onRetry={() => local.refetch()} /></div>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {local.data.map((explanation) => (
                    <Panel
                      key={explanation.machine_code}
                      title={
                        <span className="flex items-center gap-2.5">
                          <MachineLink code={explanation.machine_code} />
                          {explanation.machine_name}
                        </span>
                      }
                      description={`Predicted RUL ${explanation.predicted_rul?.toFixed(0)} h · why this prediction differs from average`}
                    >
                      <ShapBars explanation={explanation} compact />
                    </Panel>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </>
  );
}
