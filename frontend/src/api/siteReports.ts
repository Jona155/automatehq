import client from './client';
import type { MultiSiteHours } from '../types';

export type ReportType = 'summary' | 'salary';
export type ReportCellKind = 'input' | 'calculated' | 'protected';
export type ReportCellValue = string | number | null;

export interface ReportDayValue {
  hours: number | null;
  status: string | null;
}

export interface ReportModelCell {
  row: number;
  col: number;
  value: ReportCellValue;
  kind: ReportCellKind;
  employee_id?: string;
  day?: number;
  formula?: string;
  note?: string;
  fill?: string;
  bold?: boolean;
  number_format?: string;
}

export interface ReportModelEmployee {
  id: string;
  full_name: string;
  passport_id: string | null;
  external_employee_id: string | null;
  row?: number;
  col?: number;
}

export interface ReportModel {
  report_type: ReportType;
  sheet_title: string;
  rtl: boolean;
  row_count: number;
  col_count: number;
  col_widths: Record<string, number>;
  cells: ReportModelCell[];
  orientation: 'employees_as_columns' | 'employees_as_rows';
  days_in_month: number;
  employees: ReportModelEmployee[];
  total_row?: number;
  instruction_row?: number;
  /** Summary only: employee id -> day -> text shown for a day worked at another site. */
  other_site_labels?: Record<string, Record<string, string>>;
}

export interface ReportAdjustmentInfo {
  employee_id: string;
  day: number;
  value: ReportDayValue;
  source: ReportDayValue;
  conflict: boolean;
  updated_by_name: string | null;
  updated_at: string | null;
}

export interface ReportCellText {
  employee_id: string;
  day: number;
  text: string;
}

/** A day of an employee in the report that holds data counted at another site. */
export interface ReportDayElsewhere {
  employee_id: string;
  day: number;
  site_id: string;
  site_name: string | null;
  value: ReportDayValue;
}

export interface SiteReportPayload {
  site: { id: string; name: string };
  processing_month: string;
  report_type: ReportType;
  revision: number;
  model: ReportModel;
  adjustments: ReportAdjustmentInfo[];
  notes: ReportCellText[];
  day_comments: ReportCellText[];
  orphan_adjustments: { employee_id: string; day: number; value: ReportDayValue }[];
  status_labels: Record<string, string>;
  employee_count: number;
  has_unapproved_cards: boolean;
  /** Save response only: manual cards created for employees who had no work card. */
  created_manual_cards?: number;
  load_options: { approved_only: boolean; include_inactive: boolean };
  /** Whether any employee in this report worked at another site this month. */
  has_other_site_days: boolean;
  /** Whether those days name the other site (preview and download alike). */
  show_other_site_names: boolean;
  /**
   * Days counted at another site. They cannot be edited in this report until
   * they are moved to its site (``moveSiteReportDays``).
   */
  days_at_other_sites: ReportDayElsewhere[];
  /** Employees whose month is split between sites: hours per site and in all (keyed by employee id). */
  multi_site_hours?: Record<string, MultiSiteHours>;
  /** Move response only: how many days changed site, and how many had nothing to move. */
  moved_days?: number;
  skipped_days?: number;
  /**
   * Whether this user may change the report (GET only; absent on a save or move
   * response, which only an editor can reach anyway). False for an operator
   * manager, who sees the report read-only.
   */
  can_edit?: boolean;
}

export interface ReportCellChange {
  employee_id: string;
  day: number;
  value?: ReportCellValue;
  /**
   * What the cell showed when the report was loaded. The server rejects the
   * edit if the data changed since, instead of overwriting someone else's edit.
   */
  expected?: ReportCellValue;
  /** Drops a leftover legacy adjustment (an edit saved by the first editor). */
  reset?: boolean;
}

export interface ReportSaveError {
  employee_id: string | null;
  day: number | null;
  message: string;
  field?: string;
}

const toProcessingMonth = (month: string) => (/^\d{4}-\d{2}$/.test(month) ? `${month}-01` : month);

let enabledPromise: Promise<boolean> | null = null;

/** Whether the report editor is switched on for this deployment (cached per page load). */
export const getReportEditorEnabled = (): Promise<boolean> => {
  if (!enabledPromise) {
    enabledPromise = client
      .get<{ data: { enabled: boolean } }>('/sites/report-editor/status')
      .then((response) => Boolean(response.data.data?.enabled))
      .catch(() => {
        enabledPromise = null;
        return false;
      });
  }
  return enabledPromise;
};

export const getSiteReport = async (
  siteId: string,
  reportType: ReportType,
  month: string,
  options?: { showOtherSiteNames?: boolean },
) => {
  const response = await client.get<{ data: SiteReportPayload }>(`/sites/${siteId}/reports/${reportType}`, {
    params: {
      processing_month: toProcessingMonth(month),
      show_other_site_names: options?.showOtherSiteNames ? 'true' : 'false',
    },
  });
  return response.data.data;
};

export const saveSiteReport = async (
  siteId: string,
  reportType: ReportType,
  month: string,
  body: { base_revision: number; cells: ReportCellChange[]; notes: ReportCellText[]; show_other_site_names?: boolean },
) => {
  const response = await client.put<{ data: SiteReportPayload }>(`/sites/${siteId}/reports/${reportType}`, {
    processing_month: toProcessingMonth(month),
    ...body,
  });
  return response.data.data;
};

/**
 * Changes which site employee-days count toward; hours, status and note are
 * kept. Returns the report as it is afterwards.
 */
export const moveSiteReportDays = async (
  siteId: string,
  reportType: ReportType,
  month: string,
  body: {
    base_revision: number;
    target_site_id: string;
    days: { employee_id: string; day: number }[];
    show_other_site_names?: boolean;
  },
) => {
  const response = await client.post<{ data: SiteReportPayload }>(`/sites/${siteId}/reports/${reportType}/move-days`, {
    processing_month: toProcessingMonth(month),
    ...body,
  });
  return response.data.data;
};

/**
 * Approves an employee's month exactly as the report shows it: days other
 * cards hold that the report does not show are not folded in. Other cards
 * still waiting for review are approved as superseded. Returns the report as
 * it is afterwards.
 */
export const approveSiteReportEmployee = async (
  siteId: string,
  reportType: ReportType,
  month: string,
  body: { base_revision: number; employee_id: string; show_other_site_names?: boolean },
) => {
  const response = await client.post<{ data: SiteReportPayload }>(`/sites/${siteId}/reports/${reportType}/approve-employee`, {
    processing_month: toProcessingMonth(month),
    ...body,
  });
  return response.data.data;
};
