// Mirrors backend/app/schemas/common.py. Keep the two in sync.

export type Role =
  | "administrator"
  | "operations_manager"
  | "maintenance_engineer"
  | "technician"
  | "viewer";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  organization_id: number;
  organization_name: string | null;
  is_active: boolean;
  last_login_at: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Facility {
  id: number;
  name: string;
  code: string;
  city: string | null;
  country: string | null;
}

export interface SensorSnapshot {
  ts: string;
  temperature_c: number | null;
  vibration_mm_s: number | null;
  pressure_bar: number | null;
  speed_rpm: number | null;
  load_pct: number | null;
  source: string;
}

export interface PredictionSnapshot {
  ts: string;
  health_score: number | null;
  failure_probability: number | null;
  rul_hours: number | null;
  model_name: string;
  model_version: string;
}

export type MachineStatus = "running" | "idle" | "maintenance" | "offline";
export type Criticality = "low" | "medium" | "high";

export interface Machine {
  id: number;
  code: string;
  name: string;
  equipment_type: string;
  equipment_label: string;
  manufacturer: string;
  model: string;
  location: string;
  facility: Facility;
  criticality: Criticality;
  status: MachineStatus;
  last_maintenance_at: string | null;
  next_maintenance_due: string | null;
  latest_reading: SensorSnapshot | null;
  prediction: PredictionSnapshot | null;
}

export interface MachineComponent {
  id: number;
  name: string;
  category: string;
  part_number: string | null;
  installed_on: string | null;
  expected_life_hours: number | null;
}

export interface MaintenanceRecord {
  id: number;
  performed_at: string;
  kind: string;
  component_category: string | null;
  summary: string;
  downtime_hours: number | null;
  cost: number | null;
  outcome: string | null;
  source: string;
}

export interface MachineDetail extends Machine {
  serial_number: string | null;
  installed_on: string | null;
  maintenance_interval_days: number;
  components: MachineComponent[];
  maintenance_history: MaintenanceRecord[];
}

export interface TelemetrySeries {
  machine_code: string;
  source_labels: string[];
  points: SensorSnapshot[];
}

export interface CountItem {
  key: string;
  label: string;
  count: number;
}

export interface DashboardSummary {
  generated_at: string;
  total_machines: number;
  by_status: CountItem[];
  by_equipment_type: CountItem[];
  by_facility: CountItem[];
  by_criticality: CountItem[];
  active_alerts: number;
  pending_work_orders: number;
  overdue_maintenance: number;
  predictions: {
    models_available: boolean;
    average_health_score: number | null;
    machines_scored: number;
    predicted_failures_24h: number | null;
  };
  telemetry: {
    readings_last_24h: number;
    latest_reading_at: string | null;
    sources: string[];
  };
  maintenance: {
    window_days: number;
    records: number;
    downtime_hours: number;
    cost: number;
    by_kind: CountItem[];
    data_sources: string[];
  };
  upcoming_maintenance: {
    machine_code: string;
    machine_name: string;
    equipment_label: string;
    facility_code: string;
    due: string;
    days_until: number;
  }[];
  recent_maintenance: {
    machine_code: string;
    machine_name: string;
    performed_at: string;
    kind: string;
    summary: string;
    downtime_hours: number | null;
  }[];
}

export interface TelemetryActivity {
  hours: number;
  sources: string[];
  buckets: {
    bucket: string;
    readings: number;
    avg_temperature_c: number | null;
    avg_vibration_mm_s: number | null;
    avg_load_pct: number | null;
  }[];
}

export interface EquipmentTypeOption {
  key: string;
  label: string;
}

// ---------- intelligence (backend/app/schemas/ml.py) ----------

export type RiskLevel = "critical" | "high" | "medium" | "low";
export type Metrics = Record<string, number>;

export interface ModelSummary {
  id: number;
  name: string;
  version: string;
  task: "rul" | "failure_classification" | "anomaly" | "fault_classification";
  algorithm: string;
  dataset: string | null;
  dataset_version: string | null;
  stage: "production" | "benchmark" | "archived";
  trained_at: string | null;
  mlflow_run_id: string | null;
  test_metrics: Metrics | null;
  validation_metrics: Metrics | null;
  protocol: string | null;
}

export interface ModelDetail extends ModelSummary {
  params: Record<string, string | number>;
  evaluation: {
    test_points?: { unit: number; actual: number; predicted: number }[];
    training_curve?: { epoch: number; val_rmse: number }[];
    per_class?: { label: string; precision: number; recall: number; f1: number; support: number }[];
    confusion_matrix?: number[][];
    classes?: string[];
  };
}

export interface RiskRow {
  machine_code: string;
  machine_name: string;
  equipment_label: string;
  criticality: Criticality;
  status: MachineStatus;
  failure_probability: number | null;
  rul_hours: number | null;
  health_score: number | null;
  risk_level: RiskLevel | null;
  scored_at: string;
  model_name: string;
  model_version: string;
}

export interface MlOverview {
  models_registered: number;
  machines_total: number;
  machines_scored: number;
  risk_counts: CountItem[];
  anomalies_24h: number;
  anomalies_7d: number;
  unscored_reason: string | null;
}

export interface PredictionPoint {
  ts: string;
  rul_hours: number | null;
  failure_probability: number | null;
  health_score: number | null;
}

export interface Explanation {
  machine_code: string;
  machine_name: string;
  scored_at: string;
  predicted_rul: number | null;
  model_name: string;
  model_version: string;
  method: string | null;
  base_value: number | null;
  unit: string | null;
  contributions: { feature: string; label: string; shap: number; value: number }[] | null;
  other_features_shap: number | null;
  /** Ground truth, when it exists: a benchmark engine's RUL file, or the simulator's own state. */
  benchmark: {
    dataset_unit?: number;
    true_rul_cycles?: number;
    source?: "simulator";
    true_rul_hours?: number;
    rul_cap_hours?: number;
  } | null;
}

export interface MachinePredictions {
  machine_code: string;
  points: PredictionPoint[];
  explanation: Explanation | null;
}

export interface AnomalyEvent {
  id: number;
  machine_code: string;
  machine_name: string;
  ts: string;
  score: number;
  sensor: string | null;
  description: string | null;
  model_name: string | null;
  threshold: number | null;
}

export interface GlobalImportance {
  model_name: string;
  model_version: string;
  dataset: string | null;
  method: string;
  rows: number;
  features: { feature: string; label: string; mean_abs_shap: number }[];
}

export interface RiskTrend {
  hours: number;
  points: { ts: string; mean_failure_probability: number; machines_high_risk: number; machines_scored: number }[];
}

// ---------- live telemetry (backend/app/api/telemetry.py) ----------

export interface SimulatorFault {
  key: string;
  label: string;
  description: string;
  component: string;
}

export interface SimulatorMachine {
  code: string;
  name: string;
  equipment_label: string;
  status: MachineStatus;
  failed: boolean;
  fault: { key: string; label: string; severity: number; strength: number } | null;
  true_wear: number;
  true_rul_hours: number | null;
  load_setpoint: number | null;
  temperature_offset: number;
}

export interface SimulatorStatus {
  running: boolean;
  tick_seconds: number;
  ticks: number;
  bus_backend: "memory" | "redis-streams";
  model_scoring: boolean;
  scorer_status: string;
  last_event_at: string | null;
  subscribers: number;
  faults: SimulatorFault[];
  machines: SimulatorMachine[];
}

export interface LiveReading {
  code: string;
  temperature_c: number;
  vibration_mm_s: number;
  pressure_bar: number;
  speed_rpm: number;
  load_pct: number;
  stopped: boolean;
  anomaly?: boolean;
  rul_hours?: number;
  failure_probability?: number;
}

export interface LiveAlert {
  id: number;
  machine_code: string;
  machine_name: string;
  category: string;
  severity: "medium" | "high" | "critical";
  title: string;
  description: string;
}

export type TelemetryMessage =
  | { type: "tick"; tick: number; ts: string; running: boolean; readings: LiveReading[]; alerts: LiveAlert[] }
  | { type: "reset" }
  | { type: "hello" | "heartbeat"; running: boolean };

export interface DataSources {
  stream: { backend: string; running: boolean; last_event_at: string | null };
  sources: { source: string; readings: number; machines: number; first_at: string | null; last_at: string | null }[];
  datasets: Record<string, { title: string; publisher: string; url: string; sha256: string; bytes: number; downloaded_at: string }>;
}

// ---------- knowledge base (backend/app/api/knowledge.py) ----------

export type RetrievalMode = "hybrid_rerank" | "hybrid" | "dense" | "bm25";

export interface KnowledgeDocument {
  id: number;
  title: string;
  filename: string;
  doc_type: string;
  equipment_type: string | null;
  equipment_model: string | null;
  version: string | null;
  page_count: number | null;
  chunk_count: number | null;
  status: "pending" | "indexed" | "failed";
  origin: "demo_corpus" | "maintenance_records" | "upload";
  error: string | null;
  created_at: string;
}

export interface KnowledgeChunk {
  id: number;
  ordinal: number;
  heading: string;
  page: number | null;
  component: string | null;
  text: string;
}

export interface KnowledgeDocumentDetail extends KnowledgeDocument {
  chunks: KnowledgeChunk[];
}

export interface KnowledgeHit {
  chunk_id: number;
  document_id: number;
  title: string;
  filename: string;
  doc_type: string;
  equipment_type: string | null;
  heading: string;
  page: number | null;
  component: string | null;
  text: string;
  citation: string;
  scores: {
    dense: number | null;
    dense_rank: number | null;
    bm25: number | null;
    bm25_rank: number | null;
    rrf: number;
    rerank: number | null;
  };
}

export interface KnowledgeSearchResponse {
  query: string;
  requested_mode: RetrievalMode;
  mode: RetrievalMode;
  results: KnowledgeHit[];
}

export interface KnowledgeStatus {
  dense_available: boolean;
  reranker_available: boolean;
  embedding_model: string | null;
  reranker_model: string | null;
  vector_store: string | null;
  keyword_index: string;
  chunks_indexed: number;
  degraded_reason: string | null;
  effective_mode: RetrievalMode;
}

export interface KnowledgeEvaluation {
  evaluated_at: string;
  questions: number;
  top_k: number;
  chunks_indexed: number;
  embedding_model: string | null;
  reranker_model: string | null;
  modes: Record<string, { hit_at_1: number; hit_at_3: number; hit_at_5: number; mrr: number }>;
  misses: Record<string, { question: string; expected: string; top_result: string | null }[]>;
  caveat: string;
}
