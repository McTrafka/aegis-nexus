// АВТОГЕНЕРИРУЕМЫЙ ФАЙЛ — не редактировать вручную.
// Источник: AEGIS NEXUS API 0.21.0-working (OpenAPI 3.1.0)
// Обновление: npm run gen:api

export interface components {
  schemas: {
    ActionCreate: {
      action_type: "mitigate" | "transfer" | "accept" | "avoid";
      description?: string | null;
      due_date?: string | null;
      owner_user_id?: string | null;
      title: string;
    };
    ActionPage: {
      items: (components["schemas"]["ActionRead"])[];
      total: number;
    };
    ActionRead: {
      action_type: string;
      completed_at: string | null;
      created_at: string;
      created_by: string;
      description: string | null;
      due_date: string | null;
      evidence: string | null;
      id: string;
      owner_user_id: string | null;
      risk_id: string;
      status: string;
      title: string;
      updated_at: string;
      version_no: number;
    };
    ActionUpdate: {
      description?: string | null;
      due_date?: string | null;
      evidence?: string | null;
      owner_user_id?: string | null;
      status?: "planned" | "in_progress" | "completed" | "cancelled" | null;
      title?: string | null;
    };
    ApiContractResponse: {
      openapi_url: string;
      status: string;
      version: string;
    };
    ApprovedMappingSummary: {
      id: string;
      mapping_checksum: string;
      policy_snapshot_checksum: string;
      snapshot_valid: boolean;
      version_no: number;
    };
    AssessmentCreate: {
      impact: number;
      likelihood: number;
      rationale?: string | null;
      residual_impact?: number | null;
      residual_likelihood?: number | null;
    };
    AssessmentPage: {
      items: (components["schemas"]["AssessmentRead"])[];
      total: number;
    };
    AssessmentRead: {
      assessed_at: string;
      assessed_by: string;
      checksum: string;
      id: string;
      impact: number;
      inherent_band: string;
      inherent_score: number;
      likelihood: number;
      method_version: string;
      rationale: string | null;
      residual_band: string | null;
      residual_impact: number | null;
      residual_likelihood: number | null;
      residual_score: number | null;
      risk_id: string;
    };
    Body_upload_external_dataset_api_v1_ml_external_datasets_uploads_post: {
      file: string;
    };
    Body_upload_import_api_v1_imports_post: {
      files: (string)[];
    };
    BooleanTransform: {
      kind: "boolean";
      missing: "false" | "true" | "category";
    };
    CategoricalTransform: {
      kind: "categorical";
      max_categories: number;
      min_frequency: number;
      missing: "category" | "mode";
    };
    CommonCauseCreate: {
      conditional_probability?: number | string | null;
      external_key: string;
      name: string;
      shock_strength: number | string;
      start_step?: number;
      target_component_ids: (string)[];
    };
    ComparisonCreate: {
      baseline_run_id: string;
      treated_run_id: string;
    };
    ComponentCreate: {
      capacity?: number | string | null;
      component_type: string;
      criticality: "low" | "medium" | "high" | "critical";
      external_key: string;
      name: string;
    };
    ComponentPage: {
      items: (components["schemas"]["ComponentRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ComponentProvenancePage: {
      items: (components["schemas"]["ComponentProvenanceRead"])[];
    };
    ComponentProvenanceRead: {
      confidence: string;
      field_name: string | null;
      note: string | null;
      observed_at: string;
      source_dataset_version_id: string | null;
      source_ref: string | null;
      source_sha256: string | null;
      source_type: "manual" | "csv" | "json" | "synthetic" | "document" | "derived";
      verification_status: "unverified" | "reviewed" | "approved" | "rejected";
      verified_by_role: "Admin" | "Modeler" | "Analyst" | "Viewer" | null;
    };
    ComponentRead: {
      capacity: string | null;
      component_type: string;
      created_at: string;
      criticality: "low" | "medium" | "high" | "critical";
      external_key: string;
      id: string;
      model_id: string;
      name: string;
      updated_at: string;
    };
    ComponentUpdate: {
      capacity?: number | string | null;
      component_type?: string | null;
      criticality?: "low" | "medium" | "high" | "critical" | null;
      external_key?: string | null;
      name?: string | null;
    };
    ControlEffectCreate: {
      multiplier: number | string;
      parameter_name: "failure_probability_multiplier" | "propagation_probability_multiplier" | "recovery_time_multiplier";
      protective_control_id: string;
      target_id: string;
      target_type: "component" | "dependency" | "redundancy_group";
    };
    ControlSetCreate: {
      effects: (components["schemas"]["ControlEffectCreate"])[];
      model_id: string;
      name: string;
    };
    ControlSetPage: {
      items: (components["schemas"]["ControlSetRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ControlSetRead: {
      checksum: string | null;
      created_at: string;
      effect_count: number;
      id: string;
      model_id: string;
      name: string;
      organization_id: string;
      published_at: string | null;
      status: string;
      version_no: number;
    };
    DatasetCreate: {
      max_runs?: number;
      name: string;
    };
    DatasetPage: {
      items: (components["schemas"]["DatasetRead"])[];
      total: number;
    };
    DatasetRead: {
      checksum: string;
      created_at: string;
      feature_schema_version: string;
      id: string;
      name: string;
      row_count: number;
      validation_status: string;
      version_no: number;
    };
    DependencyCreate: {
      delay_steps?: number;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      dependent_id: string;
      propagation_probability?: number | string | null;
      provider_id: string;
      weight: number | string;
    };
    DependencyPage: {
      items: (components["schemas"]["DependencyRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    DependencyRead: {
      created_at: string;
      delay_steps: number;
      dependency_type: "hard" | "soft" | "capacity" | "data" | "control";
      dependent_id: string;
      id: string;
      model_id: string;
      propagation_probability: string | null;
      provider_id: string;
      updated_at: string;
      weight: string;
    };
    DependencyUpdate: {
      delay_steps?: number | null;
      dependency_type?: "hard" | "soft" | "capacity" | "data" | "control" | null;
      dependent_id?: string | null;
      propagation_probability?: number | string | null;
      provider_id?: string | null;
      weight?: number | string | null;
    };
    ExecutionSemantics: {
      description: string;
      kind: "conditional_on_initial_failures" | "sampled_iterations";
      mode: "deterministic" | "monte_carlo";
      [key: string]: unknown;
    };
    ExperimentalReadinessRead: {
      approved_mapping_id: string | null;
      blockers: (components["schemas"]["TrainingBlockerRead"])[];
      can_create_mapping: boolean;
      can_prepare: boolean;
      can_train: boolean;
      dataset_version_id: string;
      eligible: boolean;
      experimental_training_enabled: boolean;
      granted: boolean;
      label: "Эксперимент · внешние данные · не проверено";
      preparation_id: string | null;
      preparation_status: "queued" | "running" | "succeeded" | "failed" | "cancelled" | null;
      purpose: "experimental_ml";
    };
    ExperimentalSplitRows: {
      test: number;
      train: number;
      validation: number;
    };
    ExperimentalTrainingRunCreate: {
      alpha?: number | string;
      mapping_id: string;
      preparation_id: string;
      seed?: number;
    };
    ExperimentalTrainingRunPage: {
      items: (components["schemas"]["ExperimentalTrainingRunRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ExperimentalTrainingRunRead: {
      algorithm: string;
      artifact_checksum: string | null;
      asset_sha256: string;
      attempt: number;
      completed_at: string | null;
      config_checksum: string;
      created_at: string;
      created_by: string;
      dataset_version_id: string;
      design_width: number | null;
      failure_code: "checksum_drift.mapping" | "checksum_drift.profile" | "checksum_drift.policy_snapshot" | "checksum_drift.asset" | "checksum_drift.config" | "policy.blocked" | "mapping.not_approved" | "mapping.unsupported" | "accounting.row_count_mismatch" | "accounting.sum_mismatch" | "schema.header_mismatch" | "schema.type_mismatch" | "split.group_overlap" | "split.min_rows" | "limits.rows_exceeded" | "limits.timeout" | "limits.memory" | "lease_expired" | "internal_error" | "train.prep_mismatch" | "train.degenerate" | null;
      hyperparameters: {
        [key: string]: unknown;
      };
      id: string;
      label: "Эксперимент · внешние данные · не проверено";
      mapping_checksum: string;
      mapping_id: string;
      max_attempts: number;
      metrics: {
        [key: string]: unknown;
      } | null;
      policy_snapshot_checksum: string;
      preparation_id: string;
      preparation_result_checksum: string;
      result_checksum: string | null;
      rows: components["schemas"]["ExperimentalSplitRows"] | null;
      seed: number;
      started_at: string | null;
      status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
      updated_at: string;
      validation_status: "experimental_external";
    };
    /** A fact the server extracted from the result. ``label`` is an untrusted name: it is never sent */
    ExplanationFact: {
      availability?: string | null;
      contribution?: string | null;
      criticality?: string | null;
      fact_id: string;
      failure_frequency?: string | null;
      final_state?: string | null;
      first_impact_step?: number | null;
      kind: "execution_mode" | "impact_score" | "quantile" | "zero_impact_share" | "iterations" | "asset_impact" | "service_impact";
      label?: string | null;
      quantile?: "p05" | "p10" | "p50" | "p90" | "p95" | null;
      service_impact?: string | null;
      value?: string | number | null;
    };
    ExplanationJobAccepted: {
      job_id: string;
      status?: "queued";
      status_url: string;
    };
    ExplanationJobError: {
      code: string;
      detail: string;
    };
    ExplanationJobRead: {
      ai_generated?: true;
      created_at: string;
      error?: components["schemas"]["ExplanationJobError"] | null;
      finished_at?: string | null;
      job_id: string;
      result?: components["schemas"]["ExplanationResult"] | null;
      run_id: string;
      started_at?: string | null;
      status: "queued" | "running" | "succeeded" | "failed";
    };
    ExplanationResult: {
      ai_generated?: true;
      facts: (components["schemas"]["ExplanationFact"])[];
      facts_sha256: string;
      llm_model: string;
      prompt_version: string;
      statements: (components["schemas"]["ExplanationStatement"])[];
      verified?: false;
    };
    ExplanationStatement: {
      fact_ids: (string)[];
      template: "mode_meaning" | "overall_impact" | "typical_and_tail" | "low_tail" | "no_impact_share" | "asset_affected" | "service_affected";
      text: string;
    };
    ExternalDatasetAssetPage: {
      items: (components["schemas"]["ExternalDatasetAssetRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ExternalDatasetAssetRead: {
      asset_format: "csv" | "json" | "ndjson" | "parquet" | "xlsx";
      byte_size: number;
      created_at: string;
      declared_media_type: string | null;
      detected_media_type: string;
      id: string;
      original_filename: string;
      sha256: string;
      status: "quarantined" | "validating" | "profiled" | "review_required" | "approved" | "rejected" | "failed";
    };
    ExternalDatasetColumnRead: {
      column_role: "feature" | "target" | "identifier" | "group" | "ignored";
      distinct_count_capped: boolean;
      distinct_count_lower_bound: number;
      expected_max: number | null;
      expected_min: number | null;
      inferred_type: "string" | "integer" | "number" | "boolean" | "date" | "datetime";
      missing_count: number;
      missing_ratio: number;
      normalized_name: string;
      nullable: boolean;
      ordinal_no: number;
      out_of_range_count: number;
      sensitivity: "none" | "personal" | "secret" | "restricted";
      source_name: string;
      type_counts: {
        [key: string]: number;
      };
    };
    ExternalDatasetDetectorRuleRead: {
      acceptable: boolean;
      code: string;
      finding_type: string;
      severity: "info" | "warning" | "critical";
      title: string;
    };
    ExternalDatasetFindingRead: {
      acceptable: boolean;
      blocking: boolean;
      code: string | null;
      column_name: string | null;
      finding_type: "personal_data" | "secret" | "duplicate" | "missing_value" | "schema" | "quality" | "target_leakage";
      id: string;
      occurrence_count: number;
      resolution: components["schemas"]["ExternalDatasetFindingResolutionRead"] | null;
      severity: "info" | "warning" | "critical";
      status: "open" | "accepted" | "resolved" | "false_positive";
      title: string | null;
    };
    ExternalDatasetFindingResolutionCreate: {
      decision: "accepted" | "false_positive";
      rationale: string;
    };
    ExternalDatasetFindingResolutionRead: {
      decided_at: string;
      decided_by: string;
      decision: "accepted" | "false_positive";
      rationale: string;
    };
    ExternalDatasetPolicyBlockerRead: {
      finding_id: string | null;
      reason: "policy.version_not_reviewable" | "policy.profile_missing" | "policy.provenance_missing" | "policy.retention_expired" | "policy.finding_unresolved" | "policy.finding_not_acceptable" | "policy.personal_data_undeclared";
    };
    ExternalDatasetPolicyRead: {
      approvable: boolean;
      blockers: (components["schemas"]["ExternalDatasetPolicyBlockerRead"])[];
    };
    ExternalDatasetProvenanceCreate: {
      contains_personal_data: boolean;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      license_or_terms: string;
      permitted_purposes: ("cyber_risk_modelling" | "model_training" | "model_validation" | "reporting" | "research")[];
      retention_until?: string | null;
      source_owner: string;
      source_uri?: string | null;
    };
    ExternalDatasetProvenanceRead: {
      contains_personal_data: boolean;
      lawful_basis: "consent" | "contract" | "legal_obligation" | "vital_interests" | "public_task" | "legitimate_interests" | "no_personal_data";
      license_or_terms: string;
      permitted_purposes: (string)[];
      recorded_at: string;
      recorded_by: string;
      retention_until: string | null;
      source_owner: string;
      source_uri: string | null;
    };
    /** New version of an existing dataset file with an explicit target column (V14.6a.1). */
    ExternalDatasetReprofileCreate: {
      dataset_name: string;
      target_column: string;
    };
    ExternalDatasetReviewDecisionCreate: {
      decision: "approved" | "rejected";
      rationale: string;
    };
    ExternalDatasetReviewDecisionRead: {
      decided_at: string;
      decided_by: string;
      decision: "approved" | "rejected";
      id: string;
      profile_checksum: string;
    };
    ExternalDatasetReviewHistoryRead: {
      decisions: (components["schemas"]["ExternalDatasetReviewDecisionRead"])[];
      submission: components["schemas"]["ExternalDatasetReviewSubmissionRead"] | null;
    };
    ExternalDatasetReviewSubmissionRead: {
      dataset_version_id: string;
      decided_at: string | null;
      id: string;
      profile_checksum: string;
      status: "pending" | "approved" | "rejected" | "superseded";
      submitted_at: string;
      submitted_by: string;
    };
    ExternalDatasetValidationJobCreate: {
      dataset_name: string;
      target_column?: string | null;
    };
    ExternalDatasetValidationJobDetail: {
      asset_id: string;
      based_on_version_id: string | null;
      completed_at: string | null;
      created_at: string;
      dataset_name: string;
      dataset_version_id: string | null;
      failure_code: string | null;
      id: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      profiler_version: string;
      report: components["schemas"]["ExternalDatasetVersionRead"] | null;
      started_at: string | null;
      status: "queued" | "running" | "completed" | "error";
      target_column: string | null;
      training_eligible: false;
    };
    ExternalDatasetValidationJobRead: {
      asset_id: string;
      based_on_version_id: string | null;
      completed_at: string | null;
      created_at: string;
      dataset_name: string;
      dataset_version_id: string | null;
      failure_code: string | null;
      id: string;
      max_rows: number;
      outcome: "profiled" | "review_required" | "failed" | null;
      profiler_version: string;
      started_at: string | null;
      status: "queued" | "running" | "completed" | "error";
      target_column: string | null;
      training_eligible: false;
    };
    ExternalDatasetVersionRead: {
      asset_id: string;
      column_count: number | null;
      columns: (components["schemas"]["ExternalDatasetColumnRead"])[];
      created_at: string;
      dataset_mode: "external";
      detector_ruleset: string | null;
      duplicate_row_count: number | null;
      failure_code: string | null;
      findings: (components["schemas"]["ExternalDatasetFindingRead"])[];
      id: string;
      missing_cell_count: number | null;
      name: string;
      policy: components["schemas"]["ExternalDatasetPolicyRead"];
      profile_checksum: string | null;
      profiled_at: string | null;
      profiler_version: string | null;
      report_format: string | null;
      row_count: number | null;
      status: "profiled" | "review_required" | "failed" | "approved" | "rejected";
      target_column: string | null;
      training_eligible: boolean;
      version_no: number;
    };
    ExternalTrainingEligibilityRead: {
      approved_mapping: components["schemas"]["ApprovedMappingSummary"] | null;
      blockers: (components["schemas"]["TrainingBlockerRead"])[];
      dataset_version_id: string;
      eligible: boolean;
      evaluated_at: string;
      experimental_training_enabled: boolean;
      rule_version: string;
      training_enabled: false;
    };
    FeatureMappingColumn: {
      column: string;
      feature_type?: "numeric" | "categorical" | "boolean" | "datetime" | null;
      role: "feature" | "target" | "identifier" | "group" | "time" | "ignore";
      transform?: components["schemas"]["NumericTransform"] | components["schemas"]["CategoricalTransform"] | components["schemas"]["BooleanTransform"] | null;
    };
    FeatureMappingCreate: {
      based_on_mapping_id?: string | null;
      columns: (components["schemas"]["FeatureMappingColumn"])[];
      feature_schema_version: string;
      split: components["schemas"]["FeatureMappingSplit"];
      target: components["schemas"]["FeatureMappingTarget"];
    };
    FeatureMappingDecisionCreate: {
      decision: "approve" | "reject";
      mapping_checksum: string;
      policy_snapshot_checksum: string;
      rationale: string;
    };
    FeatureMappingDecisionRead: {
      decided_at: string;
      decision: "approve" | "reject";
      id: string;
      voter_id: string;
    };
    FeatureMappingPage: {
      items: (components["schemas"]["FeatureMappingSummary"])[];
      limit: number;
      offset: number;
      total: number;
    };
    FeatureMappingRead: {
      approval_mode: "two_person" | "sole_holder";
      approvals_count: number;
      approvals_required: number;
      based_on_mapping_id: string | null;
      created_at: string;
      created_by: string;
      dataset_version_id: string;
      decided_at: string | null;
      decisions: (components["schemas"]["FeatureMappingDecisionRead"])[];
      feature_schema_version: string;
      holder_approved_by: string | null;
      id: string;
      mapping_checksum: string;
      mapping_document: {
        [key: string]: unknown;
      };
      policy_snapshot: {
        [key: string]: unknown;
      } | null;
      policy_snapshot_checksum: string | null;
      positive_label: "1" | "true" | null;
      profile_checksum: string;
      provenance_checksum: string | null;
      revoked_at: string | null;
      revoked_by: string | null;
      row_version: number;
      split_strategy: "group_time" | "group" | "time" | "random_stratified";
      status: "draft" | "submitted" | "approved" | "rejected" | "superseded" | "revoked";
      submitted_at: string | null;
      submitted_by: string | null;
      superseded_at: string | null;
      superseded_by: string | null;
      target_column: string;
      target_kind: "binary" | "continuous";
      updated_at: string;
      version_no: number;
    };
    FeatureMappingSplit: {
      dedup?: "exact" | "none";
      embargo_seconds?: number;
      fractions_percent: components["schemas"]["SplitFractions"];
      justification?: string | null;
      min_positive?: components["schemas"]["SplitMinimums"] | null;
      min_rows: components["schemas"]["SplitMinimums"];
      strategy: "group_time" | "group" | "time" | "random_stratified";
    };
    FeatureMappingSummary: {
      approval_mode: "two_person" | "sole_holder";
      created_at: string;
      created_by: string;
      decided_at: string | null;
      id: string;
      mapping_checksum: string;
      row_version: number;
      split_strategy: string;
      status: "draft" | "submitted" | "approved" | "rejected" | "superseded" | "revoked";
      submitted_at: string | null;
      version_no: number;
    };
    FeatureMappingTarget: {
      column: string;
      kind: "binary" | "continuous";
      positive_label?: "1" | "true" | null;
    };
    FeatureMappingUpdate: {
      columns: (components["schemas"]["FeatureMappingColumn"])[];
      feature_schema_version: string;
      split: components["schemas"]["FeatureMappingSplit"];
      target: components["schemas"]["FeatureMappingTarget"];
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
    ImportFromDatasetCreate: {
      dataset_version_id: string;
      model_name?: string | null;
    };
    ImportFromDatasetCreated: {
      content_sha256: string;
      format: "json";
      import_id: string;
      preview_url: string;
      size_bytes: number;
      source_dataset_version_id: string;
      source_sha256: string;
      status: "uploaded";
      validate_url: string;
    };
    ImportPreview: {
      committed_model_id: string | null;
      content_sha256: string;
      format: string;
      import_id: string;
      original_filename: string;
      size_bytes: number;
      status: string;
      validation_report: {
        [key: string]: unknown;
      } | null;
    };
    ImportUploaded: {
      content_sha256: string;
      format: string;
      import_id: string;
      preview_url: string;
      size_bytes: number;
      status: string;
      validate_url: string;
    };
    ImportValidationAccepted: {
      import_id: string;
      issue_count: number;
      preview_url: string;
      status: string;
      validation_status: string;
    };
    InfrastructureReadinessCheck: {
      code: "schema" | "file_sha256" | "provenance" | "usage_rights" | "privacy_findings" | "organization";
      passed: boolean;
      reasons: (string)[];
    };
    /** Server checks of one dataset version for the purpose infrastructure_model. */
    InfrastructureReadinessRead: {
      can_import: boolean;
      checks: (components["schemas"]["InfrastructureReadinessCheck"])[];
      dataset_version_id: string;
      granted: boolean;
      purpose: "infrastructure_model";
      ready: boolean;
      records: components["schemas"]["InfrastructureRecordCounts"] | null;
      records_schema: "infrastructure-records-1.0";
      source_sha256: string;
    };
    InfrastructureRecordCounts: {
      business_service?: number;
      component?: number;
      dependency?: number;
      service_component?: number;
    };
    LiveResponse: {
      status: string;
    };
    /** What the reviewer kept after editing the draft, and the import that carries it. */
    LlmDraftAccept: {
      components_kept: number;
      dependencies_kept: number;
      dependencies_removed: number;
      dependencies_reversed: number;
      import_id: string;
    };
    LlmDraftAccepted: {
      accepted?: true;
      import_id: string;
      job_id: string;
    };
    LlmDraftJobAccepted: {
      job_id: string;
      status?: "queued";
      status_url: string;
    };
    LlmDraftJobError: {
      code: string;
      detail: string;
    };
    LlmDraftJobRead: {
      ai_generated?: true;
      created_at: string;
      error?: components["schemas"]["LlmDraftJobError"] | null;
      finished_at?: string | null;
      job_id: string;
      result?: components["schemas"]["LlmDraftResult"] | null;
      started_at?: string | null;
      status: "queued" | "running" | "succeeded" | "failed";
    };
    LlmDraftRequest: {
      name?: string | null;
      text: string;
    };
    LlmDraftResult: {
      ai_generated?: true;
      counts: {
        [key: string]: number;
      };
      defaults_applied: (string)[];
      draft: {
        [key: string]: unknown;
      };
      input_sha256: string;
      llm_model: string;
      validation: {
        [key: string]: unknown;
      };
      warnings: (string)[];
    };
    LoginRequest: {
      password: string;
      username: string;
    };
    ModelCreate: {
      description?: string | null;
      name: string;
    };
    ModelUpdate: {
      description?: string | null;
      name?: string | null;
    };
    ModelValidationReport: {
      counts: {
        [key: string]: number;
      };
      issues: ({
        [key: string]: unknown;
      })[];
      model_id: string;
      status: "valid" | "invalid";
    };
    ModelVersionCreate: {
      description?: string | null;
      name?: string | null;
    };
    MonteCarloQuantiles: {
      p05?: string | null;
      p10?: string | null;
      p50: string;
      p90: string;
      p95: string;
      [key: string]: unknown;
    };
    MonteCarloSummary: {
      confidence_interval_95?: {
        [key: string]: string;
      } | null;
      iterations: number;
      master_seed: number;
      quantiles: components["schemas"]["MonteCarloQuantiles"];
      representative_trace?: string | null;
      zero_impact_iterations?: number | null;
      zero_impact_share?: string | null;
      [key: string]: unknown;
    };
    NumericTransform: {
      kind: "numeric";
      missing: "median" | "mean" | "zero";
      outliers: "none" | "clip" | "winsorize";
      scale: "zscore" | "minmax" | "none";
    };
    ParameterSetCreate: {
      max_steps?: number;
      mode?: "deterministic" | "monte_carlo";
      model_id: string;
      monte_carlo_iterations?: number | null;
      name: string;
      parameters?: {
        [key: string]: unknown;
      };
      step_duration_minutes?: number | string;
    };
    ParameterSetPage: {
      items: (components["schemas"]["ParameterSetRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ParameterSetRead: {
      checksum: string | null;
      created_at: string;
      id: string;
      max_steps: number;
      mode: string;
      model_id: string;
      monte_carlo_iterations: number | null;
      name: string;
      organization_id: string;
      parameters: {
        [key: string]: unknown;
      };
      published_at: string | null;
      status: string;
      step_duration_minutes: string;
      version_no: number;
    };
    PredictionCreate: {
      run_id: string;
    };
    PredictionRead: {
      created_at: string;
      feature_checksum: string;
      id: string;
      model_id: string;
      predicted_impact_score: number;
      prediction_checksum: string;
      risk_band: string;
      run_id: string;
      validation_status: string;
    };
    PrepJobCreate: {
      mapping_id: string;
    };
    PrepJobPage: {
      items: (components["schemas"]["PrepJobRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    PrepJobRead: {
      asset_sha256: string;
      attempt: number;
      config_checksum: string;
      created_at: string;
      dataset_version_id: string;
      failure_code: "checksum_drift.mapping" | "checksum_drift.profile" | "checksum_drift.policy_snapshot" | "checksum_drift.asset" | "checksum_drift.config" | "policy.blocked" | "mapping.not_approved" | "mapping.unsupported" | "accounting.row_count_mismatch" | "accounting.sum_mismatch" | "schema.header_mismatch" | "schema.type_mismatch" | "split.group_overlap" | "split.min_rows" | "limits.rows_exceeded" | "limits.timeout" | "limits.memory" | "lease_expired" | "internal_error" | null;
      finished_at: string | null;
      id: string;
      kind: "prepare";
      mapping_checksum: string;
      mapping_id: string;
      max_attempts: number;
      policy_snapshot_checksum: string;
      profile_checksum: string;
      requested_by: string;
      result: components["schemas"]["PrepResult"] | null;
      result_checksum: string | null;
      started_at: string | null;
      status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
      updated_at: string;
    };
    /** Aggregates and checksums only: no dataset values, identifiers or group values. */
    PrepResult: {
      config_checksum: string;
      design_width: number;
      excluded: {
        [key: string]: number;
      };
      group_overlap: 0;
      groups: components["schemas"]["PrepSplitGroups"];
      levels_per_categorical: {
        [key: string]: number;
      };
      preprocessing_checksum: string;
      result_checksum: string;
      rows: components["schemas"]["PrepSplitRows"];
      rows_read: number;
      split_checksum: string;
    };
    PrepSplitGroups: {
      test: number;
      total: number;
      train: number;
      validation: number;
    };
    PrepSplitRows: {
      test: number;
      train: number;
      validation: number;
    };
    ProtectiveControlCreate: {
      control_type: string;
      description?: string | null;
      name: string;
    };
    ProtectiveControlRead: {
      checksum: string | null;
      control_type: string;
      created_at: string;
      description: string | null;
      id: string;
      name: string;
      organization_id: string;
      published_at: string | null;
      status: string;
      version_no: number;
    };
    PublicationDecision: {
      decision_note?: string | null;
    };
    ReadyResponse: {
      database: string;
      status: string;
    };
    RiskCreate: {
      asset_ids?: (string)[];
      category: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational";
      code: string;
      description?: string | null;
      model_id?: string | null;
      owner_user_id?: string | null;
      source_run_id?: string | null;
      title: string;
    };
    RiskDashboard: {
      by_band: {
        [key: string]: number;
      };
      by_status: {
        [key: string]: number;
      };
      open_actions: number;
      overdue_actions: number;
      total: number;
    };
    RiskPage: {
      items: (components["schemas"]["RiskRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    RiskRead: {
      action_count: number;
      assessment_count: number;
      asset_ids: (string)[];
      category: string;
      code: string;
      created_at: string;
      created_by: string;
      description: string | null;
      id: string;
      latest_inherent_band: string | null;
      latest_inherent_score: number | null;
      latest_residual_band: string | null;
      latest_residual_score: number | null;
      model_id: string | null;
      open_action_count: number;
      organization_id: string;
      owner_user_id: string | null;
      source_run_id: string | null;
      status: string;
      title: string;
      updated_at: string;
      version_no: number;
    };
    RiskUpdate: {
      category?: "cyber" | "availability" | "confidentiality" | "integrity" | "third_party" | "compliance" | "operational" | null;
      description?: string | null;
      owner_user_id?: string | null;
      status?: "identified" | "assessed" | "treatment_planned" | "accepted" | "closed" | null;
      title?: string | null;
    };
    Role: "Admin" | "Modeler" | "Analyst" | "Viewer";
    RunAccepted: {
      correlation_id: string;
      result_url: string;
      run_id: string;
      status: string;
      status_url: string;
    };
    RunCreate: {
      control_set_id?: string | null;
      include_trace?: boolean;
      iterations?: number | null;
      master_seed: number;
      parameter_set_version_id: string;
      scenario_version_id: string;
    };
    RunPage: {
      items: (components["schemas"]["RunRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    RunRead: {
      control_set_id: string | null;
      created_at: string;
      current_step: number | null;
      error: {
        [key: string]: unknown;
      } | null;
      finished_at: string | null;
      id: string;
      impact_method_version: string;
      iteration_count: number | null;
      iterations_completed: number | null;
      master_seed: number;
      mode: string;
      model_id: string;
      parameter_set_version_id: string;
      phase: string;
      progress_percent: number;
      scenario_version_id: string;
      simulator_version: string;
      started_at: string | null;
      status: string;
      updated_at: string;
      validation_status: string;
    };
    ScenarioCreate: {
      common_cause_events?: (components["schemas"]["CommonCauseCreate"])[];
      description?: string | null;
      model_id: string;
      name: string;
      recoveries?: (components["schemas"]["ScenarioRecoveryCreate"])[];
      seeds?: (components["schemas"]["ScenarioSeedCreate"])[];
    };
    ScenarioRecoveryCreate: {
      component_id: string;
      recovery_start_delay_steps?: number;
      recovery_time_steps?: number;
    };
    ScenarioSeedCreate: {
      component_id: string;
      initial_failure_probability?: number | string | null;
      initial_state: "degraded" | "failed";
      start_step?: number;
    };
    ScenarioVersionPage: {
      items: (components["schemas"]["ScenarioVersionRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    ScenarioVersionRead: {
      checksum: string | null;
      created_at: string;
      description: string | null;
      model_id: string;
      name: string;
      organization_id: string;
      published_at: string | null;
      scenario_id: string;
      status: string;
      validation_status: string;
      version_id: string;
      version_no: number;
    };
    /** GET /simulation-runs/{run_id}/result: the stored result document plus fields added when read. */
    SimulationResultDocument: {
      execution_semantics?: components["schemas"]["ExecutionSemantics"] | null;
      impact_score: string;
      monte_carlo?: components["schemas"]["MonteCarloSummary"] | null;
      run_id: string;
      validation_status: string;
      [key: string]: unknown;
    };
    SplitFractions: {
      test: number;
      train: number;
      validation: number;
    };
    SplitMinimums: {
      test: number;
      train: number;
      validation: number;
    };
    TrainCreate: {
      alpha?: number;
      dataset_id: string;
      name: string;
    };
    TrainingBlockerRead: {
      code: string;
    };
    UserSummary: {
      id: string;
      roles: (components["schemas"]["Role"])[];
      username: string;
    };
    ValidationError: {
      ctx?: {
        [key: string]: unknown;
      };
      input?: {
        [key: string]: unknown;
      };
      loc: (string | number)[];
      msg: string;
      type: string;
    };
    VersionResponse: {
      checked_at: string;
      document_status: string;
      environment: string;
      name: string;
      version: string;
    };
    aegis_nexus__routers__infrastructure__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__infrastructure__ModelRead"])[];
      limit: number;
      offset: number;
      total: number;
    };
    aegis_nexus__routers__infrastructure__ModelRead: {
      archived_at: string | null;
      checksum: string | null;
      created_at: string;
      created_by: string;
      description: string | null;
      id: string;
      name: string;
      organization_id: string;
      published_at: string | null;
      status: "draft" | "validating" | "published" | "archived";
      updated_at: string;
      version_no: number;
    };
    aegis_nexus__routers__ml__ModelPage: {
      items: (components["schemas"]["aegis_nexus__routers__ml__ModelRead"])[];
      total: number;
    };
    aegis_nexus__routers__ml__ModelRead: {
      algorithm: string;
      checksum: string;
      created_at: string;
      dataset_id: string;
      feature_schema_version: string;
      id: string;
      metrics: {
        [key: string]: unknown;
      };
      name: string;
      published_at?: string | null;
      status: "draft" | "published" | "archived";
      version_no: number;
    };
  };
}
