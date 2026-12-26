export interface Business {
  id: string;
  name: string;
  code: string;
  is_active: boolean;
  default_month_cutoff_day?: number | null;
}

export interface User {
  id: string;
  business_id: string | null;
  full_name: string;
  email: string;
  phone_number?: string;
  role: 'ADMIN' | 'OPERATOR_MANAGER' | 'EMPLOYEE' | 'RESPONSIBLE_EMPLOYEE' | 'APPLICATION_MANAGER' | 'FIELD_MANAGER' | 'ACCOUNTANT';
  is_active: boolean;
  created_at: string;
  updated_at: string;
  business?: Business;
}

export interface Site {
  id: string;
  business_id: string;
  site_name: string;
  site_code?: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  employee_count?: number;
  responsible_employee_id?: string | null;
  field_manager_id?: string | null;
  field_manager_name?: string | null;
  /** Report-only routing for a site with no field manager — missing-cards report only. */
  report_manager_id?: string | null;
  report_manager_name?: string | null;
  hourly_tariff?: number | null;
  contractor_emails?: string[] | null;
  contractor_phone_number?: string | null;
  contractor_id?: string | null;
  contractor_name?: string | null;
  expected_work_cards_per_month?: number | null;
}

export interface ContractorSite {
  id: string;
  site_name: string;
  site_code?: string | null;
  is_active: boolean;
}

export interface Contractor {
  id: string;
  business_id: string;
  name: string;
  email?: string | null;
  phone_number?: string | null;
  address?: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  site_count: number;
  employee_count: number;
  sites: ContractorSite[];
}

export type EmployeeStatus = 'ACTIVE' | 'REPORTED_IN_SPARK' | 'REPORTED_RETURNED_FROM_ESCAPE';

export interface Employee {
  id: string;
  business_id: string;
  site_id: string;
  full_name: string;
  passport_id: string;
  phone_number: string;
  status?: EmployeeStatus | null;
  external_employee_id?: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  site?: Site;
}

export interface EmployeeImportRow {
  row_number: number | null;
  employee_id?: string | null;
  passport_id: string | null;
  full_name: string | null;
  phone_number: string | null;
  site_name: string | null;
  site_id: string | null;
  status_raw: string | null;
  status: EmployeeStatus | null;
  external_employee_id: string | null;
  is_active?: boolean;
  action: 'create' | 'update' | 'deactivate' | 'no_change' | 'error';
  changes: Array<{ field: string; from: string | boolean | null; to: string | boolean | null }>;
  errors: Array<string | { code: string; details?: any }>;
  warnings: Array<string | { code: string; details?: any }>;
  current?: {
    full_name: string | null;
    phone_number: string | null;
    site_id: string | null;
    site_name: string | null;
    status: EmployeeStatus | null;
    external_employee_id: string | null;
    is_active?: boolean;
  } | null;
}

export interface EmployeeImportSummary {
  create: number;
  update: number;
  deactivate: number;
  no_change: number;
  error: number;
  total: number;
}

export interface SiteTariffImportRow {
  row_number: number;
  site_name_from_file: string;
  matched_site_id: string | null;
  matched_site_name: string | null;
  current_tariff: number | null;
  new_tariff: number | null;
  current_phone: string | null;
  new_phone: string | null;
  current_emails: string[] | null;
  new_emails: string[] | null;
  field_manager_present: boolean;
  current_field_manager_id: string | null;
  current_field_manager_name: string | null;
  current_field_manager_phone: string | null;
  new_field_manager_id: string | null;
  new_field_manager_name: string | null;
  new_field_manager_phone: string | null;
  field_manager_phone_input: string | null;
  field_manager_unresolved: boolean;
  action: 'update' | 'no_change' | 'error';
  errors: string[];
  warnings: string[];
}

export interface SiteTariffImportSummary {
  update: number;
  no_change: number;
  error: number;
  total: number;
}

export interface AuthResponse {
  success: boolean;
  message: string;
  data: {
    token: string;
    user: User;
  };
}

export interface WorkCard {
  id: string;
  business_id: string;
  site_id: string;
  employee_id: string | null;
  processing_month: string;
  review_status: 'NEEDS_ASSIGNMENT' | 'NEEDS_REVIEW' | 'APPROVED' | 'REJECTED';
  approved_by_user_id: string | null;
  approved_at: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  source?: string | null;
  original_filename?: string | null;
  source_page_number?: number | null;
  source_page_position?: 'TOP' | 'BOTTOM' | 'FULL' | null;
  telegram_caption?: string | null;
  monthly_total_hours?: number | string | null;
  /** The received cards were marked as the month's full submission (missing-cards view). */
  completes_month?: boolean;
  employee?: Employee;
  site?: Site;
}

export interface CardGroup {
  groupKey: string;
  employee: Employee | null;
  extractedName: string | null;
  extractedPassportId: string | null;
  cards: WorkCard[];
  cardCount: number;
  aggregateStatus: WorkCard['review_status'];
  hasMultiple: boolean;
  earliestUpload: string;
  latestUpload: string;
}

export type DayStatus = 'VACATION' | 'SICK' | 'INTERNATIONAL_VISA' | 'HOLIDAY' | 'WORK_ACCIDENT';

export interface DayEntry {
  id: string;
  work_card_id: string;
  day_of_month: number;
  from_time: string | null;
  to_time: string | null;
  total_hours: number | null;
  day_status: DayStatus | null;
  // Per-day site override: when set, this day is attributed to this site instead
  // of the work card's own site (employee transferred mid-month). null = inherit.
  attributed_site_id?: string | null;
  source?: string | null;
  // Free-text reviewer note for this day, exported as a cell comment in the Excel.
  comment?: string | null;
  is_valid?: boolean;
  // The shown value comes from an approved source.
  is_approved?: boolean;
  // The day sits in the approved zone (approved, or day-of-month <= the approved
  // boundary). Automatic extraction from later cards leaves these days alone;
  // the admin can still edit them by clicking.
  is_protected?: boolean;
  updated_by_user_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface EmployeeUploadStatus {
  employee: Employee;
  status: 'NO_UPLOAD' | 'PENDING' | 'EXTRACTED' | 'APPROVED' | 'FAILED';
  work_card_id: string | null;
}

export interface WorkCardMonthlyBreakdownCard {
  id: string;
  review_status: WorkCard['review_status'];
  approved_at: string | null;
  created_at: string | null;
  source: string | null;
  contribution_hours: number;
  is_current: boolean;
}

export interface WorkCardMonthlyBreakdown {
  employee_id: string | null;
  processing_month: string;
  site_id: string | null;
  cards: WorkCardMonthlyBreakdownCard[];
  approved_total_hours: number;
  current_card_contribution_hours: number;
  projected_total_hours: number;
  /** The employee's hours per site this month, when they worked at more than one. */
  multi_site_hours?: MultiSiteHours | null;
}

// One card in an employee-month group — lightweight summary used to render the
// reference image strip. Bytes are fetched lazily via getWorkCardFile(id).
export interface EmployeeMonthGroupCard {
  id: string;
  review_status: WorkCard['review_status'];
  source: string | null;
  original_filename: string | null;
  created_at: string | null;
  has_file: boolean;
}

// Payload for the employee-month-centric review: one editable table (the
// primary card's merged day entries) plus every card in the group for images.
export interface EmployeeMonthGroupResponse {
  primary_card_id: string;
  cards: EmployeeMonthGroupCard[];
  day_entries: DayEntry[];
  monthly_breakdown: WorkCardMonthlyBreakdown;
}

export interface MatrixData {
  employees: Employee[];
  matrix: Record<string, Record<number, number>>; // employee_id -> day -> hours
  status_matrix: Record<string, Record<number, string>>; // employee_id -> day -> day_status
  status_map: Record<string, string | null>; // employee_id -> review_status
  monthly_totals?: Record<string, number>; // employee_id -> manual monthly total (no per-day entries)
  other_site_days?: Record<string, number[]>; // employee_id -> days worked at another (unnamed) site
  multi_site_hours?: Record<string, MultiSiteHours>; // employee_id -> hours per site, for employees split between sites
}

/** An employee's month split between sites: hours per site (most first) and in all. */
export interface MultiSiteHours {
  total: number;
  sites: { site_id: string | null; site_name: string | null; hours: number }[];
}

export interface WorkCardExtraction {
  id: string;
  work_card_id: string;
  status: 'PENDING' | 'RUNNING' | 'DONE' | 'FAILED';
  attempts: number;
  last_error: string | null;
  locked_at: string | null;
  locked_by: string | null;
  started_at: string | null;
  finished_at: string | null;
  extracted_employee_name: string | null;
  extracted_passport_id: string | null;
  matched_employee_id: string | null;
  match_method: string | null;
  match_confidence: number | null;
  model_name: string | null;
  pipeline_version: string | null;
  raw_result_jsonb?: {
    strategy?: string;
    selected_passport_id_normalized?: string | null;
    passport_id_candidates?: Array<{
      raw: string;
      normalized: string | null;
      source_region?: string | null;
      confidence?: number | null;
    }>;
    normalized_passport_candidates?: string[];
    row_quality?: WorkCardExtractionQuality | null;
    template_profile?: WorkCardTemplateProfile | null;
    targeted_reread?: {
      enabled?: boolean;
      requested_days?: number[];
      applied_days?: number[];
      error?: string;
    };
  } | null;
  normalized_result_jsonb?: {
    entries?: Array<Record<string, unknown>>;
    identity_mismatch?: boolean;
    identity_reason?: string | null;
    match_is_exact?: boolean | null;
    match_is_fuzzy?: boolean | null;
    matched_normalized_passport_id?: string | null;
    review_required_days?: number[];
    off_mark_days?: number[];
    row_quality_by_day?: Record<string, WorkCardDayQuality>;
    match_candidates?: Array<Record<string, unknown>>;
    matching_decision_reason?: string | null;
    match_distance?: number | null;
    match_candidate_count?: number | null;
    template_profile?: WorkCardTemplateProfile | null;
  } | null;
  created_at: string;
  updated_at: string;
}

export interface WorkCardDayQuality {
  row_state?: 'WORKED' | 'OFF_MARK' | 'EMPTY' | 'ILLEGIBLE' | null;
  mark_type?: 'NONE' | 'SINGLE_LINE' | 'CROSS' | 'HATCH' | null;
  row_confidence?: number | null;
  has_valid_time_pair?: boolean;
  review_required?: boolean;
  reasons?: string[];
  evidence?: string[];
}

export interface WorkCardExtractionQuality {
  review_required_days?: number[];
  off_mark_days?: number[];
  row_quality_by_day?: Record<string, WorkCardDayQuality>;
}

export interface WorkCardTemplateProfile {
  orientation?: 'landscape' | 'portrait' | 'unknown';
  image_width?: number;
  image_height?: number;
  table_sections_detected?: number;
  table_layout_confidence?: number | null;
  row_density_estimate?: number | null;
}

export interface UploadAccessRequest {
  id: string;
  token: string;
  business_id: string;
  site_id: string;
  employee_id: string;
  processing_month: string;
  created_by_user_id: string | null;
  created_at: string;
  expires_at: string | null;
  last_accessed_at: string | null;
  is_active: boolean;
  url?: string;
  employee_name?: string;
}

export type WhatsappBatchStatus = 'sent' | 'skipped' | 'failed';

export interface WhatsappBatchResultItem {
  site_id: string;
  site_name?: string;
  employee_id?: string;
  employee_name?: string;
  request_id?: string;
  status: WhatsappBatchStatus;
  reason?: string;
}

export interface WhatsappBatchResponse {
  total_requested: number;
  processing_month: string;
  sent_count: number;
  failed_count: number;
  skipped_count: number;
  results: WhatsappBatchResultItem[];
}

export interface DashboardSummary {
  month: string;
  generated_at: string;
  metrics: {
    sites: number;
    employees: number;
    work_cards: number;
  };
  sites_table: Array<{
    site_id: string;
    site_name: string;
    employee_count: number;
  }>;
  work_card_status: Array<{
    status: string;
    count: number;
  }>;
  trends: {
    months: string[];
    employees: number[];
    sites: number[];
    work_cards: number[];
  };
  sites_review_table: Array<{
    site_id: string;
    site_name: string;
    active_employee_count: number;
    employees_with_cards: number;
    missing_work_cards: number;
    approved: number;
    needs_review: number;
    needs_assignment: number;
    rejected: number;
    extractions_processing: number;
    extractions_failed: number;
    export_count: number;
    last_exported_at: string | null;
  }>;
  today_unassigned_count: number;
}

export type KanbanColumn =
  | 'MISSING_UPLOADS'
  | 'PROCESSING'
  | 'NEEDS_ASSIGNMENT'
  | 'NEEDS_REVIEW'
  | 'READY';

export interface TelegramConfig {
  is_configured: boolean;
  telegram_chat_id?: number | null;
  current_processing_month?: string | null;
  auto_advance_day?: number | null;
  is_active?: boolean;
}

export interface TelegramAdminConfig {
  id: string;
  business_id: string;
  business_name: string;
  business_code: string;
  telegram_chat_id: number;
  current_processing_month: string | null;
  auto_advance_day: number | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TelegramValidation {
  valid: boolean;
  chat_title?: string;
  chat_type?: string;
  error?: string;
}

export interface TelegramLogEntry {
  id: string;
  file_unique_id: string;
  status: 'INGESTED' | 'SKIPPED' | 'ERROR';
  error_message: string | null;
  telegram_username: string | null;
  telegram_user_id: number | null;
  message_timestamp: string | null;
  processed_at: string;
  work_card_id: string | null;
  telegram_caption?: string | null;
  media_group_id?: string | null;
}

export interface TelegramLogsResponse {
  items: TelegramLogEntry[];
  total: number;
  limit: number;
  offset: number;
}

// ─── Performance analytics (Employee Performance Analytics) ───

export type Band = 'HIGH' | 'MID' | 'LOW';

export interface TrendPoint {
  month: string;            // 'YYYY-MM'
  utilization: number | null;
}

export interface BandDistribution {
  HIGH: number;
  MID: number;
  LOW: number;
}

export interface Spread {
  stddev: number | null;
  min: number | null;
  max: number | null;
}

export interface ScorecardSite {
  site_id: string;
  site_name: string | null;
  avg_utilization: number | null;
  avg_hours: number | null;
  band: Band | null;
  employee_count: number;
  low_performer_count: number;
  spread: Spread;
  band_distribution: BandDistribution;
  trend: TrendPoint[];
}

export interface ScorecardSummary {
  total_sites: number;
  sites_meeting_criteria: number;   // avg utilization >= 70%
  total_employees: number;
  employees_below_average: number;
  employees_above_average: number;
  overall_avg_utilization: number | null;
  overall_avg_hours: number | null;
}

export interface SiteScorecard {
  period: string;
  months: string[];
  target_hours: number;
  company_avg_utilization: number | null;
  trend: TrendPoint[];              // company-wide monthly utilization trend
  summary: ScorecardSummary;
  sites: ScorecardSite[];
}

export interface SiteWorked {
  site_id: string;
  site_name: string | null;
  hours: number;
}

export interface LeaderboardEmployee {
  employee_id: string;
  full_name: string;
  /** Serial number from the employee Excel import ('מספר סידורי'). */
  external_employee_id: string | null;
  utilization_pct: number;
  band: Band;
  hours_at_site: number;
  total_hours: number;
  delta_vs_site_avg: number | null;
  delta_hours_vs_site_avg: number | null;
  is_multi_site: boolean;
  sites_worked: SiteWorked[];
  trend: TrendPoint[];
}

export interface SiteHealth {
  avg_utilization: number | null;
  avg_hours: number | null;
  band: Band | null;
  employee_count: number;
  low_performer_count: number;
  spread: Spread;
  band_distribution: BandDistribution;
  trend: TrendPoint[];
}

export interface EmployeeAnalyticsDetail {
  period: string;
  months: string[];
  site_id: string;
  site_name: string | null;
  employee_id: string;
  full_name: string;
  /** Serial number from the employee Excel import ('מספר סידורי'). */
  external_employee_id: string | null;
  utilization_pct: number;
  band: Band;
  total_hours: number;
  hours_at_site: number;
  target_hours: number;
  n_months: number;
  site_avg_utilization: number | null;
  company_avg_utilization: number | null;
  trend: TrendPoint[];
  sites_worked: SiteWorked[];
}

export interface SiteAnalyticsDetail {
  period: string;
  months: string[];
  site_id: string;
  site_name: string | null;
  target_hours: number;
  n_months: number;
  trend: TrendPoint[];              // fixed 6-month lookback for the hero chart
  site_health: SiteHealth;
  employees: LeaderboardEmployee[];
}
