// Типы доменных объектов API v1.
//
// ВНИМАНИЕ: OpenAPI-спецификация при разработке была недоступна. Поля ниже собраны по ТЗ
// и намеренно сделаны опциональными. Источник истины — /api/openapi.json:
// при расхождении правьте этот файл и нормализаторы в src/lib/result.ts,
// а не экраны. Рекомендуется заменить файл на сгенерированный
// (`npx openapi-typescript /api/openapi.json -o src/api/schema.d.ts`).

export type Uuid = string;
export type IsoDateTime = string;

export type RoleName = 'Admin' | 'Modeler' | 'Analyst' | 'Viewer';

export interface CurrentUser {
  id: Uuid;
  username?: string;
  email?: string;
  display_name?: string;
  roles?: string[];
  role?: string;
  permissions?: string[];
  [k: string]: unknown;
}

export type ModelStatus = 'draft' | 'submitted' | 'published' | 'archived';

export interface InfraComponent {
  id: string;
  name?: string;
  type?: string;
  kind?: string;
  criticality?: string;
  component_type?: string;
  [k: string]: unknown;
}

export interface InfraDependency {
  id?: string;
  source?: string;
  target?: string;
  from?: string;
  to?: string;
  type?: string;
  provider_component_id?: string;
  dependent_component_id?: string;
  dependency_type?: string;
  [k: string]: unknown;
}

export interface InfraModel {
  id: Uuid;
  name: string;
  description?: string;
  status: ModelStatus;
  version?: number | string;
  version_no?: number;
  checksum?: string;
  components?: InfraComponent[];
  dependencies?: InfraDependency[];
  business_services?: Array<{ id: string; name?: string; [k: string]: unknown }>;
  created_at?: IsoDateTime;
  updated_at?: IsoDateTime;
  published_at?: IsoDateTime;
  [k: string]: unknown;
}

export interface ValidationReport {
  valid?: boolean;
  errors?: Array<{ code?: string; message?: string; path?: string; [k: string]: unknown }>;
  warnings?: Array<{ code?: string; message?: string; path?: string; [k: string]: unknown }>;
  [k: string]: unknown;
}

export interface Scenario {
  id: Uuid;
  scenario_id?: Uuid;
  version_id?: Uuid;
  name: string;
  model_id?: Uuid;
  status?: string;
  version?: number | string;
  version_no?: number;
  checksum?: string;
  [k: string]: unknown;
}

export interface ParameterSet {
  id: Uuid;
  name: string;
  mode?: 'deterministic' | 'monte_carlo';
  master_seed?: number;
  iterations?: number;
  status?: string;
  version?: number | string;
  version_no?: number;
  monte_carlo_iterations?: number;
  checksum?: string;
  [k: string]: unknown;
}

export interface ControlSet {
  id: Uuid;
  name: string;
  status?: string;
  version?: number | string;
  version_no?: number;
  model_id?: Uuid;
  checksum?: string;
  [k: string]: unknown;
}

export type RunStatus = 'queued' | 'running' | 'cancel_requested' | 'completed' | 'failed' | 'cancelled';
export type RunMode = 'deterministic' | 'monte_carlo';

export interface SimulationRun {
  id: Uuid;
  status: RunStatus;
  mode?: RunMode;
  model_id?: Uuid;
  model_version?: number | string;
  scenario_id?: Uuid;
  scenario_version_id?: Uuid;
  parameter_set_id?: Uuid;
  parameter_set_version_id?: Uuid;
  control_set_id?: Uuid | null;
  master_seed?: number | string;
  iterations?: number;
  iteration_count?: number;
  progress?: number;
  progress_percent?: number;
  completed_iterations?: number;
  iterations_completed?: number;
  impact_score?: number;
  error?: string;
  created_at?: IsoDateTime;
  started_at?: IsoDateTime;
  finished_at?: IsoDateTime;
  completed_at?: IsoDateTime;
  [k: string]: unknown;
}

export interface MlCapabilities {
  enabled?: boolean;
  synthetic_only?: boolean;
  local_execution?: boolean;
  algorithms?: string[];
  algorithm?: string;
  feature_schema_version?: string;
  [k: string]: unknown;
}

export interface MlDataset {
  id: Uuid;
  name?: string;
  feature_schema_version?: string;
  row_count?: number;
  rows?: number;
  checksum?: string;
  created_at?: IsoDateTime;
  synthetic?: boolean;
  [k: string]: unknown;
}

export type MlModelStatus = 'trained' | 'published' | 'training' | 'failed' | 'archived' | string;

export interface MlModel {
  id: Uuid;
  name?: string;
  dataset_id?: Uuid;
  algorithm?: string;
  status?: MlModelStatus;
  metrics?: { mae?: number; rmse?: number; r2?: number; [k: string]: unknown };
  mae?: number;
  rmse?: number;
  r2?: number;
  feature_schema_version?: string;
  created_at?: IsoDateTime;
  published_at?: IsoDateTime;
  [k: string]: unknown;
}

export type RiskBand = 'low' | 'medium' | 'high' | 'critical';

export interface MlPrediction {
  predicted_impact_score?: number;
  risk_band?: RiskBand;
  model_id?: Uuid;
  simulation_run_id?: Uuid;
  run_id?: Uuid;
  [k: string]: unknown;
}

export interface HealthStatus {
  status?: string;
  version?: string;
  [k: string]: unknown;
}
