import client from './client';
import type { ReportModel, ReportType } from './siteReports';

/** 'YYYY-MM' or 'YYYY-MM-DD' -> 'YYYY-MM-01'. */
export const toMonthParam = (month: string) => (/^\d{4}-\d{2}$/.test(month) ? `${month}-01` : month);

export interface HubStatus {
  enabled: boolean;
  can_view: boolean;
  can_release: boolean;
}

export interface HubReleaseSummary {
  id: string;
  version: number;
  released_at: string;
  released_by: string | null;
  employee_count: number;
  has_unapproved_cards: boolean;
  note: string | null;
  reports: Record<ReportType, boolean>;
}

export interface HubRelease extends HubReleaseSummary {
  salary_error: string | null;
  withdrawn_at: string | null;
}

export interface HubSiteRow {
  id: string;
  name: string;
  code: string | null;
  is_active: boolean;
  contractor_name: string | null;
  release: HubReleaseSummary | null;
  note_count: number;
  message_count: number;
  /** Contractor replies received for this site-month. */
  reply_count: number;
  file_count: number;
  card_count: number;
}

export interface HubOverview {
  processing_month: string;
  sites: HubSiteRow[];
  released_count: number;
  site_count: number;
  /** Files in the month's own folder. */
  month_file_count: number;
}

export interface HubMonth {
  processing_month: string;
  site_count: number;
  file_count: number;
}

export interface HubNote {
  id: string;
  body: string;
  employee_id: string | null;
  employee_name: string | null;
  author_name: string | null;
  author_role: string | null;
  is_mine: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface HubMessage {
  id: string;
  /** A reply: the sent message it answers. */
  reply_to_id: string | null;
  /** A reply: the contractor's WhatsApp name. */
  sender_name: string | null;
  direction: 'OUT' | 'IN';
  channel: 'WHATSAPP' | 'EMAIL';
  counterpart: string;
  body: string | null;
  attachments: string[];
  status: 'SENT' | 'FAILED' | 'RECEIVED';
  error: string | null;
  sent_by: string | null;
  created_at: string;
}

export interface HubCard {
  id: string;
  file_name: string | null;
  content_type: string;
  size_bytes: number;
  review_status: string;
  created_at: string;
  page: number | null;
  notes: string | null;
}

export interface HubCardGroup {
  employee_id: string | null;
  full_name: string | null;
  passport_id: string | null;
  cards: HubCard[];
}

export interface HubContacts {
  contractor_id: string | null;
  contractor_name: string | null;
  phone: string | null;
  emails: string[];
}

export interface HubHistoryEntry {
  id: string;
  version: number;
  released_at: string;
  released_by: string | null;
  note: string | null;
  employee_count: number;
  withdrawn_at: string | null;
}

export interface HubSiteDetail {
  site: { id: string; name: string; code: string | null; hourly_tariff: number | null };
  processing_month: string;
  release: HubRelease | null;
  history: HubHistoryEntry[];
  contacts: HubContacts;
  employees: { id: string; full_name: string; passport_id: string | null }[];
  notes: HubNote[];
  messages: HubMessage[];
  cards: HubCardGroup[];
  files: HubFile[];
}

export interface HubFile {
  id: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  site_id: string | null;
  uploaded_by: string | null;
  can_delete: boolean;
  created_at: string;
}

export interface HubReleasedReport {
  release: HubRelease;
  report_type: ReportType;
  filename: string;
  model: ReportModel;
}

export interface HubReleaseStatus {
  release: HubRelease | null;
  is_stale: boolean;
  employee_count: number;
  has_unapproved_cards: boolean;
  errors: Partial<Record<ReportType, string>>;
}

type Envelope<T> = { data: T; message?: string };

export async function getHubStatus(): Promise<HubStatus> {
  const response = await client.get<Envelope<HubStatus>>('/payroll-hub/status');
  return response.data.data;
}

export async function getHubMonths(): Promise<HubMonth[]> {
  const response = await client.get<Envelope<HubMonth[]>>('/payroll-hub/months');
  return response.data.data;
}

export async function getHubOverview(month: string): Promise<HubOverview> {
  const response = await client.get<Envelope<HubOverview>>('/payroll-hub/overview', {
    params: { processing_month: toMonthParam(month) },
  });
  return response.data.data;
}

export async function getHubSite(siteId: string, month: string): Promise<HubSiteDetail> {
  const response = await client.get<Envelope<HubSiteDetail>>(`/payroll-hub/sites/${siteId}`, {
    params: { processing_month: toMonthParam(month) },
  });
  return response.data.data;
}

export async function getHubReport(
  siteId: string, month: string, reportType: ReportType, version?: number,
): Promise<HubReleasedReport> {
  const response = await client.get<Envelope<HubReleasedReport>>(`/payroll-hub/sites/${siteId}/reports/${reportType}`, {
    params: { processing_month: toMonthParam(month), ...(version ? { version } : {}) },
    timeout: 60000,
  });
  return response.data.data;
}

export async function downloadHubReport(
  siteId: string, month: string, reportType: ReportType, version?: number,
): Promise<Blob> {
  const response = await client.get(`/payroll-hub/sites/${siteId}/reports/${reportType}/download`, {
    params: { processing_month: toMonthParam(month), ...(version ? { version } : {}) },
    responseType: 'blob',
    timeout: 60000,
  });
  return response.data as Blob;
}

export async function downloadHubZip(month: string, siteIds?: string[], includeCards = true): Promise<Blob> {
  const response = await client.get('/payroll-hub/download', {
    params: {
      processing_month: toMonthParam(month),
      ...(siteIds?.length ? { site_ids: siteIds.join(',') } : {}),
      include_cards: includeCards ? 'true' : 'false',
    },
    responseType: 'blob',
    timeout: 180000,
  });
  return response.data as Blob;
}

export async function getHubCardFile(cardId: string): Promise<Blob> {
  const response = await client.get(`/payroll-hub/cards/${cardId}/file`, { responseType: 'blob', timeout: 60000 });
  return response.data as Blob;
}

export async function getReleaseStatus(siteId: string, month: string): Promise<HubReleaseStatus> {
  const response = await client.get<Envelope<HubReleaseStatus>>(`/payroll-hub/sites/${siteId}/release-status`, {
    params: { processing_month: toMonthParam(month) },
    timeout: 60000,
  });
  return response.data.data;
}

export async function releaseSiteMonth(siteId: string, month: string, note?: string): Promise<HubReleaseStatus> {
  const response = await client.post<Envelope<HubReleaseStatus>>(`/payroll-hub/sites/${siteId}/release`, {
    processing_month: toMonthParam(month),
    note: note || null,
  }, { timeout: 60000 });
  return response.data.data;
}

export async function withdrawRelease(siteId: string, month: string): Promise<HubReleaseStatus> {
  const response = await client.post<Envelope<HubReleaseStatus>>(`/payroll-hub/sites/${siteId}/withdraw`, {
    processing_month: toMonthParam(month),
  }, { timeout: 60000 });
  return response.data.data;
}

export async function getHubNotes(siteId: string, month: string): Promise<HubNote[]> {
  const response = await client.get<Envelope<HubNote[]>>(`/payroll-hub/sites/${siteId}/notes`, {
    params: { processing_month: toMonthParam(month) },
  });
  return response.data.data;
}

export async function addHubNote(
  siteId: string, month: string, body: string, employeeId?: string | null,
): Promise<HubNote[]> {
  const response = await client.post<Envelope<HubNote[]>>(`/payroll-hub/sites/${siteId}/notes`, {
    processing_month: toMonthParam(month),
    body,
    employee_id: employeeId || null,
  });
  return response.data.data;
}

export async function deleteHubNote(noteId: string): Promise<void> {
  await client.delete(`/payroll-hub/notes/${noteId}`);
}

export interface SendReportsRequest {
  channel: 'WHATSAPP' | 'EMAIL';
  report_types: ReportType[];
  body?: string;
}

export async function sendHubReports(siteId: string, month: string, request: SendReportsRequest): Promise<HubMessage[]> {
  const response = await client.post<Envelope<HubMessage[]>>(`/payroll-hub/sites/${siteId}/send`, {
    processing_month: toMonthParam(month),
    ...request,
  }, { timeout: 90000 });
  return response.data.data;
}

/** Best-effort message out of an API error. */
export function hubErrorMessage(error: unknown, fallback: string): string {
  const maybe = error as { response?: { data?: { message?: string } } };
  return maybe?.response?.data?.message || fallback;
}

export async function syncHubMessages(
  siteId: string, month: string,
): Promise<{ messages: HubMessage[]; added: number; listener_configured: boolean }> {
  const response = await client.post<Envelope<{ messages: HubMessage[]; added: number; listener_configured: boolean }>>(
    `/payroll-hub/sites/${siteId}/messages/sync`,
    { processing_month: toMonthParam(month) },
    { timeout: 30000 },
  );
  return response.data.data;
}

export async function getHubFiles(month: string, siteId?: string | null): Promise<HubFile[]> {
  const response = await client.get<Envelope<HubFile[]>>('/payroll-hub/files', {
    params: { processing_month: toMonthParam(month), ...(siteId ? { site_id: siteId } : {}) },
  });
  return response.data.data;
}

export async function uploadHubFile(month: string, file: File, siteId?: string | null): Promise<HubFile[]> {
  const form = new FormData();
  form.append('processing_month', toMonthParam(month));
  if (siteId) form.append('site_id', siteId);
  form.append('file', file);
  const response = await client.post<Envelope<HubFile[]>>('/payroll-hub/files', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
  return response.data.data;
}

export async function downloadHubFile(fileId: string): Promise<Blob> {
  const response = await client.get(`/payroll-hub/files/${fileId}/download`, { responseType: 'blob', timeout: 120000 });
  return response.data as Blob;
}

export async function deleteHubFile(fileId: string): Promise<void> {
  await client.delete(`/payroll-hub/files/${fileId}`);
}
