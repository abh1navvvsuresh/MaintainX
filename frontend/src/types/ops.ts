// Operations types: alerts, investigations, copilot, work orders, maintenance, analytics,
// administration. Mirrors backend/app/api/{operations,maintenance,system}.py.

export type Severity = "low" | "medium" | "high" | "critical";

export interface MachineRef {
  code: string;
  name: string;
  equipment_type?: string;
  equipment_label: string;
  criticality?: string;
  location?: string;
  status?: string;
}

export interface Citation {
  role?: string;
  chunk_id: number;
  citation: string;
}

export interface AlertItem {
  id: number;
  title: string;
  category: string;
  severity: Severity;
  status: "open" | "acknowledged" | "resolved";
  risk_score: number | null;
  created_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  resolution: string | null;
  description: string | null;
  data_source: string | null;
  prediction: { rul_hours: number; failure_probability: number } | null;
  machine: MachineRef;
  assignee: string | null;
  investigation: { id: number; status: string; confidence: number | null } | null;
  work_order: { id: number; code: string; approval_status: string; completion_status: string } | null;
}

export interface AlertDetail extends AlertItem {
  evidence: {
    reading?: Record<string, number>;
    residual_sigma?: Record<string, number>;
    description?: string;
    origin?: string;
  } | null;
  resolution_note: string | null;
  shap: {
    contributions: { feature: string; label: string; shap: number; value: number }[];
    base_value: number;
    unit: string;
    model: string;
    scored_at: string;
    method: string;
    other_features_shap: number;
  } | null;
  investigations: {
    id: number;
    status: string;
    trigger: string;
    started_at: string;
    confidence: number | null;
    top_hypothesis: string | null;
    summary: string | null;
    citations: Citation[];
  }[];
}

export interface Hypothesis {
  key: string;
  title: string;
  component: string;
  fault_code: string;
  confidence: number;
  data_score: number | null;
  retrieval_rank: number | null;
  retrieval_score: number;
  note: string | null;
  citation: string | null;
}

export interface CriticCheck {
  check: string;
  passed: boolean;
  blocking: boolean;
  detail: string;
}

export interface ExecutionSummary {
  id: number;
  status: "queued" | "running" | "awaiting_approval" | "completed" | "rejected" | "failed";
  current_stage: string | null;
  trigger: string;
  alert_id: number | null;
  machine: { code: string; name: string; equipment_label: string } | null;
  confidence: number | null;
  top_hypothesis: string | null;
  fault_code: string | null;
  low_confidence: boolean;
  llm_mode: string | null;
  revisions: number;
  started_at: string;
  finished_at: string | null;
  duration_seconds: number;
  error: string | null;
  work_order: { id: number; code: string; approval_status: string; completion_status: string } | null;
}

export interface AgentMessageItem {
  id: number;
  agent: string;
  agent_label: string;
  kind: "message" | "tool_call" | "retrieval" | "decision" | "error";
  content: string;
  payload: Record<string, unknown> | null;
  duration_ms: number | null;
  created_at: string;
}

export interface TechnicianOption {
  id: number;
  name: string;
  specialty: string;
  shift: string;
  available: boolean;
}

export interface ExecutionDetail extends ExecutionSummary {
  diagnosis: {
    triage?: { severity: Severity; priority: string; reasons: string[] };
    symptoms?: string;
    retrieval?: { chunk_id: number; citation: string; heading: string; doc_type: string; scores: Record<string, number | null> }[];
    signature?: { supported: boolean; reason?: string; readings?: number; observations?: string[]; sensors?: Record<string, { recent_sigma: number; baseline_sigma: number; suddenness: number }> };
    hypotheses?: Hypothesis[];
    narrative?: { summary: string; root_cause: string; reasoning: string[]; mode: string; llm_error?: string };
    plan?: { work_order_code: string; procedure: string; parts: { part_number: string; name: string | null; in_stock: boolean; on_hand: number; lead_time_days: number | null }[]; incidents: Citation[]; citations: Citation[]; estimated_hours: number | null; steps: number };
    critique?: { checks: CriticCheck[]; passed: boolean; action: string; revision: number; low_confidence: boolean };
    schedule?: { start: string; deadline: string; duration_hours: number | null; technician: { id: number; name: string; specialty: string; shift: string; open_work_orders: number } | null; notes: string[]; at_risk: boolean };
    decision?: { decision: string; comment: string | null };
  };
  messages: AgentMessageItem[];
  approvals: { subject: string; decision: string; comment: string | null; created_at: string; user: string }[];
  technicians: TechnicianOption[];
  work_order: (ExecutionSummary["work_order"] & {
    priority: string;
    root_cause: string | null;
    description: string;
    repair_steps: string[];
    required_parts: { part_number: string; name: string | null; quantity: number; in_stock: boolean }[];
    safety_precautions: string[];
    citations: Citation[];
    estimated_hours: number | null;
    scheduled_for: string | null;
    failure_category: string | null;
    technician: { id: number; name: string } | null;
  }) | null;
}

export interface WorkflowGraph {
  nodes: { id: string; label: string }[];
  edges: { source: string; target: string; label: string | null }[];
}

export interface AgentStatus {
  provider: { name: string; model: string | null; available: boolean; detail: string };
  counts: Record<string, number>;
  auto_trigger_severities: string[];
}

export interface CopilotCitation {
  n: number;
  chunk_id: number;
  citation: string;
  doc_type: string;
  relevance: number | null;
  excerpt: string;
}

export interface CopilotMessageItem {
  id?: number;
  role: "user" | "assistant";
  content: string;
  citations?: CopilotCitation[] | null;
  llm_mode?: string | null;
  action?: { execution_id: number; machine: string } | null;
  pending?: boolean;
}

export interface WorkOrderItem {
  id: number;
  code: string;
  origin: "ai" | "manual";
  priority: string;
  failure_category: string | null;
  description: string;
  root_cause: string | null;
  approval_status: "draft" | "pending_approval" | "approved" | "rejected";
  completion_status: "not_started" | "in_progress" | "completed" | "cancelled";
  scheduled_for: string | null;
  estimated_hours: number | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  machine: MachineRef;
  technician: { id: number; name: string } | null;
  progress: { done: number; total: number };
  alert_id: number | null;
  agent_execution_id: number | null;
}

export interface WorkOrderDetail extends WorkOrderItem {
  repair_steps: string[];
  checklist_state: boolean[];
  required_parts: { part_number: string; name?: string | null; quantity: number; in_stock?: boolean }[];
  safety_precautions: string[];
  citations: Citation[];
  diagnosis_feedback: string | null;
  approved_at: string | null;
  assigned_to_me: boolean;
  investigation: { id: number; status: string; confidence: number | null; low_confidence: boolean } | null;
  record: { performed_at: string; observations: string | null; replaced_components: string[]; downtime_hours: number | null; cost: number | null; outcome: string } | null;
  history: { subject: string; decision: string; comment: string | null; user: string; at: string }[];
  technicians: TechnicianOption[];
}

export interface Technician {
  id: number;
  full_name: string;
  specialty: string;
  shift: "day" | "night";
  is_available: boolean;
  facility_id: number | null;
  facility: string | null;
  has_login: boolean;
  open_work_orders: number;
  scheduled_hours: number;
  completed_30d: number;
}

export interface SparePartItem {
  id: number;
  part_number: string;
  name: string;
  category: string;
  compatible: string[];
  quantity_on_hand: number;
  reorder_level: number;
  unit_cost: number | null;
  lead_time_days: number | null;
  reserved: number;
  low_stock: boolean;
}

export interface ComponentItem {
  id: number;
  machine_code: string;
  machine_name: string;
  equipment_label: string;
  name: string;
  category: string;
  part_number: string | null;
  expected_life_hours: number | null;
  hours_in_service: number | null;
  life_used: number | null;
  since: string;
  last_replaced: string | null;
}

export interface CalendarEvent {
  kind: "work_order" | "service_due";
  id: number;
  code: string;
  date: string;
  machine_code: string;
  machine_name: string;
  priority: string;
  approval_status?: string;
  completion_status?: string;
  estimated_hours?: number | null;
  interval_days?: number;
}

export interface RepairRecord {
  id: number;
  performed_at: string;
  machine_code: string;
  machine_name: string;
  kind: string;
  component_category: string | null;
  summary: string;
  observations: string | null;
  replaced_components: string[] | null;
  downtime_hours: number | null;
  cost: number | null;
  outcome: string | null;
  technician: string | null;
  work_order_code: string | null;
  work_order_id: number | null;
  source: string;
}

export interface KeyValue {
  key: string;
  value: number;
}

export interface AnalyticsSummary {
  window_days: number;
  generated_at: string;
  machines: number;
  data_sources: string[];
  reliability: { mtbf_hours: number | null; mttr_hours: number | null; availability: number; basis: string };
  downtime: { total_hours: number; by_kind: KeyValue[]; by_facility: KeyValue[]; by_month: KeyValue[] };
  failures: { count: number; by_component: KeyValue[]; by_equipment: KeyValue[]; by_month: KeyValue[] };
  costs: { total: number; by_kind: KeyValue[]; by_equipment: KeyValue[]; by_month: KeyValue[]; corrective_share: number };
  by_machine: { code: string; name: string; equipment_label: string; downtime_hours: number; failures: number; cost: number; jobs: number; mtbf_hours: number | null }[];
  downtime_avoided: { hours: number; work_orders: number; basis: string };
  alerts: { count: number; by_category: KeyValue[]; by_severity: KeyValue[]; precision: number | null; precision_basis: string; mean_minutes_to_acknowledge: number | null; open: number };
  agents: { runs: number; by_status: KeyValue[]; approval_rate: number | null; diagnosis_accuracy: number | null; accuracy_basis: string; mean_minutes_to_decision: number | null; low_confidence_runs: number };
  models: { benchmark_rul: Record<string, number> | null; benchmark_failure: Record<string, number> | null; live_simulated_rul_mae_hours: number | null; live_predictions_compared: number };
  retrieval: { evaluated_at: string; questions: number; hit_at_1: number; hit_at_3: number; hit_at_5: number; mrr: number } | null;
}

export interface SettingItem {
  key: string;
  group: string;
  label: string;
  description: string;
  kind: "number" | "integer" | "boolean" | "choices" | "text";
  minimum: number | null;
  maximum: number | null;
  choices: string[];
  default: unknown;
  value: unknown;
  updated_at: string | null;
}

export interface Integration {
  key: string;
  name: string;
  status: "connected" | "demo" | "degraded" | "error" | "not_configured" | "not_integrated" | "disabled";
  detail: string;
  value: string | null;
}

export interface DriftReport {
  window_hours: number;
  reference_days: number;
  computed_at: string;
  method: string;
  note: string;
  sensors: { sensor: string; label: string; psi: number | null; status: string; reference_n: number; current_n: number; reference_mean?: number; current_mean?: number }[];
}

export interface AuditEntry {
  id: number;
  at: string;
  user: string | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  details: Record<string, unknown> | null;
  ip_address: string | null;
}
