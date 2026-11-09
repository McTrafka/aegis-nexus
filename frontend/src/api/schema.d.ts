// АВТОГЕНЕРИРУЕМЫЙ ФАЙЛ — не редактировать вручную.
// Источник: AEGIS NEXUS API 0.13.0-working (OpenAPI 3.1.0)
// Обновление: npm run gen:api

export interface components {
  schemas: {
    ActionCreate: {
      action_type: "mitigate" | "transfer" | "accept" | "avoid";
      title: string;
      description?: string | null;
      owner_user_id?: string | null;
      due_date?: string | null;
    };
    ActionPage: {
      items: (components["schemas"]["ActionRead"])[];
      total: number;
    };
    ActionRead: {
      id: string;
      risk_id: string;
      action_type: string;
      title: string;
      description: string | null;
      owner_user_id: string | null;
      due_date: string | null;
      status: string;
      evidence: string | null;
      version_no: number;
      created_by: string;
      created_at: string;
      updated_at: string;
      completed_at: string | null;
    };
    ActionUpdate: {
      title?: string | null;
      description?: string | null;
      owner_user_id?: string | null;
      due_date?: string | null;
      status?: "planned" | "in_progress" | "completed" | "cancelled" | null;
      evidence?: string | null;
    };
    ApiContractResponse: {
      version: string;
      status: string;
      openapi_url: string;
    };
    AssessmentCreate: {
      likelihood: number;
      impact: number;
      residual_likelihood?: number | null;
      residual_impact?: number | null;
      rationale?: string | null;
    };
    AssessmentPage: {
      items: (components["schemas"]["AssessmentRead"])[];
      total: number;
    };
    AssessmentRead: {
      id: string;
      risk_id: string;
      method_version: string;
      likelihood: number;
      impact: number;
      inherent_score: number;
      inherent_band: string;
      residual_likelihood: number | null;
      residual_impact: number | null;
      residual_score: number | null;
      residual_band: string | null;
      rationale: string | null;
      checksum: string;
      assessed_by: string;
      assessed_at: string;
    };
    Body_upload_external_dataset_api_v1_ml_external_datasets_uploads_post: {
      file: string;
    };
    Body_upload_import_api_v1_imports_post: {
      files: (string)[];
    };
    CommonCauseCreate: {
      external_key: string;
      name: string;
      start_step?: number;
      conditional_probability?: number | string | null;
      shock_strength: number | string;
      target_component_ids: (string)[];
    };
    ComparisonCreate: {
      baseline_run_id: string;
      treated_run_id: string;
    };
    ComponentCreate: {
      external_key: string;
      name: string;
      component_type: string;
      criticality: "low" | "medium" | "high" | "critical";
      capacity?: number | string | null;
    };
    ComponentPage: {
      items: (components["schemas"]["ComponentRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ComponentRead: {
      id: string;
      model_id: string;
      external_key: string;
      name: string;
      component_type: string;
      criticality: "low" | "medium" | "high" | "critical";
      capacity: string | null;
      created_at: string;
      updated_at: string;
    };
    ComponentUpdate: {
      external_key?: string | null;
      name?: string | null;
      component_type?: string | null;
      criticality?: "low" | "medium" | "high" | "critical" | null;
      capacity?: number | string | null;
    };
    ControlEffectCreate: {
      protective_control_id: string;
      target_type: "component" | "dependency" | "redundancy_group";
      target_id: string;
      parameter_name: "failure_probability_multiplier" | "propagation_probability_multiplier" | "recovery_time_multiplier";
      multiplier: number | string;
    };
    ControlSetCreate: {
      model_id: string;
      name: string;
      effects: (components["schemas"]["ControlEffectCreate"])[];
    };
    ControlSetPage: {
      items: (components["schemas"]["ControlSetRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ControlSetRead: {
      id: string;
      organization_id: string;
      model_id: string;
      name: string;
      version_no: number;
      status: string;
      checksum: string | null;
      effect_count: number;
      created_at: string;
      published_at: string | null;
    };
    DatasetCreate: {
      name: string;
      max_runs?: number;
    };
    DatasetPage: {
      items: (components["schemas"]["DatasetRead"])[];
      total: number;
    };
    DatasetRead: {
      id: string;
      name: string;
      version_no: number;
      feature_schema_version: string;
      row_count: number;
      checksum: string;
      validation_status: string;
      created_at: string;
    };
    DependencyCreate: {
      provider_id: string;
      dependent_id: string;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      weight: number | string;
      propagation_probability?: number | string | null;
      delay_steps?: number;
    };
    DependencyPage: {
      items: (components["schemas"]["DependencyRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    DependencyRead: {
      id: string;
      model_id: string;
      provider_id: string;
      dependent_id: string;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      weight: string;
      propagation_probability: string | null;
      delay_steps: number;
      created_at: string;
      updated_at: string;
    };
    DependencyUpdate: {
      provider_id?: string | null;
      dependent_id?: string | null;
      dependency_type?: "hard" | "soft" | "capacity" | "data" | "control" | null;
      weight?: number | string | null;
      propagation_probability?: number | string | null;
      delay_steps?: number | null;
    };
    ExternalDatasetAssetRead: {
      id: string;
      original_filename: string;
      asset_format: "csv" | "json" | "ndjson" | "parquet" | "xlsx";
      declared_media_type: string | null;
      detected_media_type: string;
      byte_size: number;
      sha256: string;
      status: "quarantined" | "validating" | "profiled" | "review_required" | "failed";
      created_at: string;
    };
    ExternalDatasetColumnRead: {
      ordinal_no: number;
      source_name: string;
      normalized_name: string;
      inferred_type: "string" | "integer" | "number" | "boolean" | "date" | "datetime";
      column_role: "feature" | "target" | "identifier" | "group" | "ignored";
      nullable: boolean;
      sensitivity: "none" | "personal" | "secret" | "restricted";
      missing_count: number;
      missing_ratio: number;
      distinct_count_lower_bound: number;
      distinct_count_capped: boolean;
      type_counts: {
        [key: string]: number;
      };
      expected_min: number | null;
      expected_max: number | null;
      out_of_range_count: number;
    };
    ExternalDatasetDetectorRuleRead: {
      code: string;
      finding_type: string;
      severity: "info" | "warning" | "critical";
      title: string;
      acceptable: boolean;
    };
    ExternalDatasetFindingRead: {
      id: string;
      finding_type: "personal_data" | "secret" | "duplicate" | "missing_value" | "schema" | "quality" | "target_leakage";
      severity: "info" | "warning" | "critical";
      column_name: string | null;
      occurrence_count: number;
      status: "open" | "accepted" | "resolved" | "false_positive";
      code: string | null;
      title: string | null;
      acceptable: boolean;
      blocking: boolean;
      resolution: components["schemas"]["ExternalDatasetFindingResolutionRead"] | null;
    };
    ExternalDatasetFindingResolutionCreate: {
      decision: "accepted" | "false_positive";
      rationale: string;
    };
    ExternalDatasetFindingResolutionRead: {
      decision: "accepted" | "false_positive";
      rationale: string;
      decided_by: string;
      decided_at: string;
    };
    ExternalDatasetPolicyBlockerRead: {
      reason: "policy.version_not_reviewable" | "policy.profile_missing" | "policy.provenance_missing" | "policy.retention_expired" | "policy.finding_unresolved" | "policy.finding_not_acceptable" | "policy.personal_data_undeclared";
      finding_id: string | null;
    };
    ExternalDatasetPolicyRead: {
      approvable: boolean;
      blockers: (components["schemas"]["ExternalDatasetPolicyBlockerRead"])[];
    };
    ExternalDatasetProvenanceCreate: {
      source_owner: string;
      source_uri?: string | null;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      permitted_purposes: ("cyber_risk_modelling" | "model_training" | "model_validation" | "reporting" | "research")[];
      license_or_terms: string;
      contains_personal_data: boolean;
      retention_until?: string | null;
    };
    ExternalDatasetProvenanceRead: {
      source_owner: string;
      source_uri: string | null;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      permitted_purposes: (string)[];
      license_or_terms: string;
      contains_personal_data: boolean;
      retention_until: string | null;
      recorded_by: string;
      recorded_at: string;
    };
    ExternalDatasetValidationJobCreate: {
      dataset_name: string;
      target_column?: string | null;
    };
    ExternalDatasetValidationJobDetail: {
      id: string;
      asset_id: string;
      dataset_name: string;
      target_column: string | null;
      status: "queued" | "running" | "completed" | "error";
      profiler_version: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      failure_code: string | null;
      dataset_version_id: string | null;
      training_eligible: false;
      created_at: string;
      started_at: string | null;
      completed_at: string | null;
      report: components["schemas"]["ExternalDatasetVersionRead"] | null;
    };
    ExternalDatasetValidationJobRead: {
      id: string;
      asset_id: string;
      dataset_name: string;
      target_column: string | null;
      status: "queued" | "running" | "completed" | "error";
      profiler_version: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      failure_code: string | null;
      dataset_version_id: string | null;
      training_eligible: false;
      created_at: string;
      started_at: string | null;
      completed_at: string | null;
    };
    ExternalDatasetVersionRead: {
      id: string;
      asset_id: string;
      name: string;
      version_no: number;
      dataset_mode: "external";
      status: "profiled" | "review_required" | "failed" | "approved";
      training_eligible: false;
      target_column: string | null;
      row_count: number | null;
      column_count: number | null;
      missing_cell_count: number | null;
      duplicate_row_count: number | null;
      profiler_version: string | null;
      report_format: string | null;
      detector_ruleset: string | null;
      profile_checksum: string | null;
      failure_code: string | null;
      created_at: string;
      profiled_at: string | null;
      policy: components["schemas"]["ExternalDatasetPolicyRead"];
      columns: (components["schemas"]["ExternalDatasetColumnRead"])[];
      findings: (components["schemas"]["ExternalDatasetFindingRead"])[];
    };
    HTTPValidationError: {
      detail?: (components["schemas"]["ValidationError"])[];
    };
    ImportCommitted: {
      import_id: string;
      model_id: string;
      model_status: string;
      model_url: string;
    };
    ImportPreview: {
      import_id: string;
      status: string;
      format: string;
      original_filename: string;
      size_bytes: number;
      content_sha256: string;
      validation_report: {
        [key: string]: unknown;
      } | null;
      committed_model_id: string | null;
    };
    ImportUploaded: {
      import_id: string;
      format: string;
      status: string;
      size_bytes: number;
      content_sha256: string;
      validate_url: string;
      preview_url: string;
    };
    ImportValidationAccepted: {
      import_id: string;
      status: string;
      validation_status: string;
      preview_url: string;
      issue_count: number;
    };
    LiveResponse: {
      status: string;
    };
    LoginRequest: {
      username: string;
      password: string;
    };
    ModelCreate: {
      name: string;
      description?: string | null;
    };
    ModelUpdate: {
      name?: string | null;
      description?: string | null;
    };
    ModelValidationReport: {
      status: "valid" | "invalid";
      model_id: string;
      counts: {
        [key: string]: number;
      };
      issues: ({
        [key: string]: unknown;
      })[];
    };
    ModelVersionCreate: {
      name?: string | null;
      description?: string | null;
    };
    ParameterSetCreate: {
      model_id: string;
      name: string;
      mode?: "deterministic" | "monte_carlo";
      max_steps?: number;
      step_duration_minutes?: number | string;
      monte_carlo_iterations?: number | null;
      parameters?: {
        [key: string]: unknown;
      };
    };
    ParameterSetPage: {
      items: (components["schemas"]["ParameterSetRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ParameterSetRead: {
      id: string;
      organization_id: string;
      model_id: string;
      name: string;
      version_no: number;
      mode: string;
      max_steps: number;
      step_duration_minutes: string;
      monte_carlo_iterations: number | null;
      parameters: {
        [key: string]: unknown;
      };
      checksum: string | null;
      status: string;
      created_at: string;
      published_at: string | null;
    };
    PredictionCreate: {
      run_id: string;
    };
    PredictionRead: {
      id: string;
      model_id: string;
      run_id: string;
      predicted_impact_score: number;
      risk_band: string;
      validation_status: string;
      feature_checksum: string;
      prediction_checksum: string;
      created_at: string;
    };
    ProtectiveControlCreate: {
      name: string;
      control_type: string;
      description?: string | null;
    };
    ProtectiveControlRead: {
      id: string;
      organization_id: string;
      name: string;
      control_type: string;
      version_no: number;
      status: string;
      description: string | null;
      checksum: string | null;
      created_at: string;
      published_at: string | null;
    };
    PublicationDecision: {
      decision_note?: string | null;
    };
    ReadyResponse: {
      status: string;
      database: string;
    };
    RiskCreate: {
      code: string;
      title: string;
      description?: string | null;
      category: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational";
      owner_user_id?: string | null;
      model_id?: string | null;
      source_run_id?: string | null;
      asset_ids?: (string)[];
    };
    RiskDashboard: {
      total: number;
      by_status: {
        [key: string]: number;
      };
      by_band: {
        [key: string]: number;
      };
      overdue_actions: number;
      open_actions: number;
    };
    RiskPage: {
      items: (components["schemas"]["RiskRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    RiskRead: {
      id: string;
      organization_id: string;
      code: string;
      title: string;
      description: string | null;
      category: string;
      status: string;
      owner_user_id: string | null;
      model_id: string | null;
      source_run_id: string | null;
      version_no: number;
      asset_ids: (string)[];
      latest_inherent_score: number | null;
      latest_inherent_band: string | null;
      latest_residual_score: number | null;
      latest_residual_band: string | null;
      assessment_count: number;
      action_count: number;
      open_action_count: number;
      created_by: string;
      created_at: string;
      updated_at: string;
    };
    RiskUpdate: {
      title?: string | null;
      description?: string | null;
      category?: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational" | null;
      status?: "identified" | "assessed" | "treatment_planned" | "accepted" | "closed" | null;
      owner_user_id?: string | null;
    };
    Role: "Admin" | "Modeler" | "Analyst" | "Viewer";
    RunAccepted: {
      run_id: string;
      status: string;
      status_url: string;
      result_url: string;
      correlation_id: string;
    };
    RunCreate: {
      scenario_version_id: string;
      parameter_set_version_id: string;
      control_set_id?: string | null;
      master_seed: number;
      iterations?: number | null;
      include_trace?: boolean;
    };
    RunPage: {
      items: (components["schemas"]["RunRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    RunRead: {
      id: string;
      model_id: string;
      scenario_version_id: string;
      parameter_set_version_id: string;
      mode: string;
      control_set_id: string | null;
      status: string;
      phase: string;
      progress_percent: number;
      current_step: number | null;
      iterations_completed: number | null;
      iteration_count: number | null;
      simulator_version: string;
      impact_method_version: string;
      master_seed: number;
      validation_status: string;
      error: {
        [key: string]: unknown;
      } | null;
      created_at: string;
      updated_at: string;
      started_at: string | null;
      finished_at: string | null;
    };
    ScenarioCreate: {
      name: string;
      description?: string | null;
      model_id: string;
      seeds?: (components["schemas"]["ScenarioSeedCreate"])[];
      recoveries?: (components["schemas"]["ScenarioRecoveryCreate"])[];
      common_cause_events?: (components["schemas"]["CommonCauseCreate"])[];
    };
    ScenarioRecoveryCreate: {
      component_id: string;
      recovery_start_delay_steps?: number;
      recovery_time_steps?: number;
    };
    ScenarioSeedCreate: {
      component_id: string;
      initial_state: "degraded" | "failed";
      start_step?: number;
      initial_failure_probability?: number | string | null;
    };
    ScenarioVersionPage: {
      items: (components["schemas"]["ScenarioVersionRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    ScenarioVersionRead: {
      scenario_id: string;
      version_id: string;
      organization_id: string;
      model_id: string;
      name: string;
      description: string | null;
      version_no: number;
      status: string;
      validation_status: string;
      checksum: string | null;
      created_at: string;
      published_at: string | null;
    };
    TrainCreate: {
      dataset_id: string;
      name: string;
      alpha?: number;
    };
    UserSummary: {
      id: string;
      username: string;
      roles: (components["schemas"]["Role"])[];
    };
    ValidationError: {
      loc: (string | number)[];
      msg: string;
      type: string;
      input?: {
        [key: string]: unknown;
      };
      ctx?: {
        [key: string]: unknown;
      };
    };
    VersionResponse: {
      name: string;
      version: string;
      document_status: string;
      environment: string;
      checked_at: string;
    };
    aegis_nexus__routers__infrastructure__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__infrastructure__ModelRead"])[];
      total: number;
      limit: number;
      offset: number;
    };
    aegis_nexus__routers__infrastructure__ModelRead: {
      id: string;
      organization_id: string;
      version_no: number;
      status: "draft" | "validating" | "published" | "archived";
      name: string;
      description: string | null;
      checksum: string | null;
      created_by: string;
      created_at: string;
      updated_at: string;
      published_at: string | null;
      archived_at: string | null;
    };
    aegis_nexus__routers__ml__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__ml__ModelRead"])[];
      total: number;
    };
    aegis_nexus__routers__ml__ModelRead: {
      id: string;
      dataset_id: string;
      name: string;
      version_no: number;
      status: "draft" | "published" | "archived";
      algorithm: string;
      feature_schema_version: string;
      metrics: {
        [key: string]: unknown;
      };
      checksum: string;
      created_at: string;
      published_at?: string | null;
    };
  };
}
