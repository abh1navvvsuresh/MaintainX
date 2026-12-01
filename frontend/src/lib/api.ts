import type {
  KnowledgeDocument,
  KnowledgeDocumentDetail,
  KnowledgeEvaluation,
  KnowledgeSearchResponse,
  KnowledgeStatus,
  DataSources,
  SimulatorStatus,
  AnomalyEvent,
  Explanation,
  GlobalImportance,
  MachinePredictions,
  MlOverview,
  ModelDetail,
  ModelSummary,
  RiskRow,
  RiskTrend,
  DashboardSummary,
  EquipmentTypeOption,
  Facility,
  LoginResponse,
  Machine,
  MachineDetail,
  Page,
  TelemetryActivity,
  TelemetrySeries,
  User,
} from "@/types/api";

// Requests go to the Next.js origin and are proxied to FastAPI (see next.config.ts),
// so the httpOnly session cookie is same-origin and never readable from JavaScript.
const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; query?: Query; signal?: AbortSignal } = {},
): Promise<T> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const url = `${BASE}${path}${search.size ? `?${search}` : ""}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      credentials: "same-origin",
      headers: options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : undefined,
      body: options.body instanceof FormData ? options.body : options.body ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Cannot reach the API. Is the backend running?");
  }

  if (response.status === 204) return undefined as T;
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = payload?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `Request failed (${response.status})`,
    );
  }
  return payload as T;
}

export interface MachineListParams {
  search?: string;
  equipment_type?: string;
  status?: string;
  facility_id?: number;
  criticality?: string;
  risk?: string;
  sort?: string;
  order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export const api = {
  login: (email: string, password: string) =>
    request<LoginResponse>("/auth/login", { method: "POST", body: { email, password } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: (signal?: AbortSignal) => request<User>("/auth/me", { signal }),

  machines: (params: MachineListParams, signal?: AbortSignal) =>
    request<Page<Machine>>("/machines", { query: { ...params }, signal }),
  machine: (code: string, signal?: AbortSignal) =>
    request<MachineDetail>(`/machines/${encodeURIComponent(code)}`, { signal }),
  machineTelemetry: (code: string, hours: number, signal?: AbortSignal) =>
    request<TelemetrySeries>(`/machines/${encodeURIComponent(code)}/telemetry`, {
      query: { hours },
      signal,
    }),

  dashboardSummary: (days: number, signal?: AbortSignal) =>
    request<DashboardSummary>("/dashboard/summary", { query: { days }, signal }),
  telemetryActivity: (hours: number, signal?: AbortSignal) =>
    request<TelemetryActivity>("/dashboard/telemetry-activity", { query: { hours }, signal }),

  mlOverview: (signal?: AbortSignal) => request<MlOverview>("/ml/overview", { signal }),
  models: (signal?: AbortSignal) => request<ModelSummary[]>("/ml/models", { signal }),
  model: (id: number, signal?: AbortSignal) => request<ModelDetail>(`/ml/models/${id}`, { signal }),
  risk: (signal?: AbortSignal) => request<RiskRow[]>("/ml/risk", { signal }),
  riskTrend: (hours: number, signal?: AbortSignal) =>
    request<RiskTrend>("/ml/risk-trend", { query: { hours }, signal }),
  anomalies: (params: { days: number; machine?: string }, signal?: AbortSignal) =>
    request<AnomalyEvent[]>("/ml/anomalies", { query: params, signal }),
  globalImportance: (signal?: AbortSignal) =>
    request<GlobalImportance | null>("/ml/explanations/global", { signal }),
  explanations: (signal?: AbortSignal) => request<Explanation[]>("/ml/explanations", { signal }),
  machinePredictions: (code: string, hours: number, signal?: AbortSignal) =>
    request<MachinePredictions>(`/ml/machines/${encodeURIComponent(code)}/predictions`, {
      query: { hours },
      signal,
    }),

  simulator: (signal?: AbortSignal) => request<SimulatorStatus>("/telemetry/simulator", { signal }),
  simulatorAction: (action: "start" | "pause" | "reset") =>
    request<SimulatorStatus>(`/telemetry/simulator/${action}`, { method: "POST" }),
  simulatorConfig: (tick_seconds: number) =>
    request<SimulatorStatus>("/telemetry/simulator", { method: "PATCH", body: { tick_seconds } }),
  injectFault: (code: string, fault: string, severity: number) =>
    request<SimulatorStatus>(`/telemetry/simulator/machines/${encodeURIComponent(code)}/fault`, {
      method: "POST",
      body: { fault, severity },
    }),
  clearFault: (code: string) =>
    request<SimulatorStatus>(`/telemetry/simulator/machines/${encodeURIComponent(code)}/fault`, { method: "DELETE" }),
  setSimulatorParams: (code: string, body: { load_setpoint: number | null; temperature_offset: number }) =>
    request<SimulatorStatus>(`/telemetry/simulator/machines/${encodeURIComponent(code)}`, { method: "PATCH", body }),
  wsTicket: () => request<{ ticket: string; expires_in: number }>("/telemetry/ws-ticket"),
  dataSources: (signal?: AbortSignal) => request<DataSources>("/telemetry/sources", { signal }),

  knowledgeStatus: (signal?: AbortSignal) => request<KnowledgeStatus>("/knowledge/status", { signal }),
  knowledgeDocuments: (signal?: AbortSignal) => request<KnowledgeDocument[]>("/knowledge/documents", { signal }),
  knowledgeDocument: (id: number, signal?: AbortSignal) =>
    request<KnowledgeDocumentDetail>(`/knowledge/documents/${id}`, { signal }),
  uploadDocument: (form: FormData) => request<KnowledgeDocument>("/knowledge/documents", { method: "POST", body: form }),
  deleteDocument: (id: number) => request<void>(`/knowledge/documents/${id}`, { method: "DELETE" }),
  loadDemoCorpus: () => request<{ added: number; skipped: number }>("/knowledge/demo-corpus", { method: "POST" }),
  knowledgeSearch: (body: {
    query: string;
    equipment_type: string | null;
    doc_type: string | null;
    mode: string;
    top_k: number;
  }) => request<KnowledgeSearchResponse>("/knowledge/search", { method: "POST", body }),
  knowledgeEvaluation: (signal?: AbortSignal) =>
    request<KnowledgeEvaluation | null>("/knowledge/evaluation", { signal }),
  runKnowledgeEvaluation: () => request<KnowledgeEvaluation>("/knowledge/evaluation", { method: "POST" }),

  facilities: (signal?: AbortSignal) => request<Facility[]>("/facilities", { signal }),
  equipmentTypes: (signal?: AbortSignal) =>
    request<EquipmentTypeOption[]>("/equipment-types", { signal }),
};
