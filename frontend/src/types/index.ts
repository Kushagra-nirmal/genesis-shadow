/**
 * TypeScript Type Definitions for Genesis Shadow Unified Interface
 * Strictly aligned with backend FastAPI models and schemas.
 */

// --- Authentication & System ---
export interface HealthStatus {
  status: string;
  service: string;
  timestamp: string;
  database: string;
  version: string;
  active_device_count?: number;
}

export interface ApiErrorDetail {
  detail: string | { [key: string]: any } | any[];
}

// --- Devices & Telemetry ---
export type DeviceType = 'desktop' | 'laptop' | 'server' | 'mobile' | 'agent';

export interface Device {
  id: string;
  name: string;
  device_type: DeviceType;
  created_at: string;
  revoked: boolean;
  public_key?: string | null;
  last_seen?: string | null;
}

export interface Telemetry {
  id?: number | string;
  device_id: string;
  cpu_percent: number;
  memory_percent: number;
  disk_percent: number;
  battery_percent?: number | null;
  uptime_seconds?: number | null;
  uptime_hours?: number | null;
  recorded_at: string;
  timestamp?: string;
  snapshot?: any;
  is_charging?: boolean | null;
  network_type?: string | null;
  created_at?: string;
}

export type CapabilityTier = 'NORMAL' | 'LIGHTWEIGHT' | 'DEFERRED' | 'INSUFFICIENT_DATA';

export interface CapabilityAssessment {
  device_id: string;
  tier: CapabilityTier;
  evaluated_at: string;
  reason: string;
  metrics_used: {
    cpu_percent?: number | null;
    memory_percent?: number | null;
    disk_percent?: number | null;
    battery_percent?: number | null;
  };
}

export interface TelemetryExplanation {
  device_id: string;
  explanation: string;
  generated_at: string;
  recommendations: string[];
}

// --- Memory Center ---
export type MemoryCategory = 'FACT' | 'PREFERENCE' | 'CONSTRAINT' | 'PROJECT_CONTEXT' | 'NOTE';
export type MemoryStatus = 'STAGED_FOR_APPROVAL' | 'APPROVED' | 'REJECTED' | 'SUPERSEDED' | 'ARCHIVED';

export interface PersonalMemory {
  id: string;
  content: string;
  category: MemoryCategory | string;
  status: MemoryStatus | string;
  source_type?: string;
  source_id?: string | null;
  key_entity?: string | null;
  superseded_by_id?: string | null;
  created_at: string;
  updated_at?: string | null;
}

export interface MemoryConflictPair {
  first: PersonalMemory;
  second: PersonalMemory;
  requires_resolution: boolean;
}

export interface PersonalMemorySuggestionCreate {
  content: string;
  category?: MemoryCategory;
  key_entity?: string;
}

export interface PersonalMemoryCorrection {
  content: string;
  explicitly_approved: boolean;
  category?: MemoryCategory;
  key_entity?: string;
}

export interface MemoryConflictResolution {
  resolution: 'REPLACE' | 'COEXIST' | 'CANCEL';
  conflicting_memory_id?: string;
  scope?: string;
}

// --- Tasks & Plans ---
export type PlanStatus = 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
export type SubtaskStatus = 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
export type ActionType = 'list_selected_folder' | 'launch_allowlisted_app' | 'inspect_device_state' | 'generic';

export interface SubTaskResponse {
  id: string;
  order_index: number;
  title: string;
  description: string;
  priority: string;
  dependencies: string[];
  completion_criteria: string;
  status: string;
  action_type?: string | null;
  parameters: Record<string, any>;
  requires_approval: boolean;
  proposal_id?: string | null;
}

export interface TaskPlanResponse {
  id: string;
  device_id?: string | null;
  goal: string;
  intent: string;
  risk_level: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' | string;
  status: PlanStatus | string;
  summary: string;
  clarification_prompt?: string | null;
  subtasks: SubTaskResponse[];
  created_at: string;
  capability_assessment?: any;
}

export interface TaskPlanRequest {
  goal: string;
  device_id?: string;
}

// --- Chat & Conversations ---
export type MessageRole = 'user' | 'assistant' | 'system';

export interface ChatMessage {
  id: string | number;
  conversation_id: string | number;
  role: MessageRole;
  content: string;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at?: string;
  store_messages: boolean;
  opt_in_context?: boolean;
  messages?: ChatMessage[];
}

export interface LLMStatus {
  connected: boolean;
  model: string;
  ollama_url: string;
  details?: Record<string, any>;
}

// --- Security & Approvals ---
export type ApprovalStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED';

export interface ProposalResponse {
  approval_id: string;
  device_id: string;
  action_type: string;
  parameters: Record<string, any>;
  risk_assessment: string;
  action_binding_hash: string;
  status: ApprovalStatus | string;
  created_at: string;
  expires_at: string;
  decision?: string | null;
  decided_at?: string | null;
  decided_by?: string | null;
  decision_reason?: string | null;
}

export interface DecisionCreate {
  decision: 'APPROVED' | 'REJECTED';
  reason?: string;
  signature?: string;
  device_id?: string;
  nonce?: string;
}

export interface AuditLogResponse {
  audit_id: string;
  approval_id?: string | null;
  event_type: string;
  actor: string;
  details: Record<string, any>;
  timestamp: string;
}

export interface ContextPreviewRequest {
  query: string;
  conversation_id?: string;
  task_plan_id?: string;
  max_total_chars?: number;
  system_instruction?: string;
}

export interface SectionBreakdownSchema {
  section_name: string;
  item_count: number;
  char_count: number;
  truncated: boolean;
}

export interface ContextPreviewResponse {
  assembled_prompt: string;
  system_instruction: string;
  total_chars: number;
  budget_max_chars: number;
  section_breakdown: Record<string, SectionBreakdownSchema>;
  included_memory_ids: string[];
  included_task_ids: string[];
  included_proposal_ids: string[];
  truncated_sections: string[];
}
