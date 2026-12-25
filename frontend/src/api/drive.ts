import client from './client';
import type { ReportType } from './siteReports';

type Envelope<T> = { data: T; message?: string };

export interface DriveStatus {
  enabled: boolean;
  can_view: boolean;
  /** Field managers see their sites' cards and files, not the reports. */
  can_see_reports: boolean;
  /** False for view-only users (operator managers): no uploads or deletes. */
  can_edit: boolean;
  /** Folders by apartment: everyone but field managers, while apartments are on. */
  can_see_apartments: boolean;
}

export interface DriveSite {
  id: string;
  name: string;
  code: string | null;
  is_active: boolean;
  contractor_name: string | null;
  month_count: number;
  card_count: number;
  file_count: number;
  /** 'YYYY-MM' */
  last_month: string | null;
}

export interface DriveEmployee {
  id: string;
  full_name: string;
  passport_id: string | null;
  is_active: boolean;
  site_name: string | null;
  month_count: number;
  card_count: number;
  last_month: string | null;
}

export interface DriveCard {
  id: string;
  file_name: string | null;
  content_type: string;
  size_bytes: number;
  review_status: string;
  created_at: string;
  notes: string | null;
  site_id: string | null;
  site_name: string | null;
}

export interface DriveEmployeeGroup {
  employee_id: string | null;
  full_name: string | null;
  passport_id: string | null;
  cards: DriveCard[];
}

export interface DriveFile {
  id: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string | null;
  can_delete: boolean;
  created_at: string;
}

export interface DriveSiteMonths {
  site: { id: string; name: string };
  months: { month: string; cards: number; employees: number; files: number }[];
}

export interface DriveSiteMonth {
  site: { id: string; name: string };
  month: string;
  reports: { type: ReportType; title: string }[];
  employees: DriveEmployeeGroup[];
  files: DriveFile[];
}

export interface DriveEmployeeRef {
  id: string;
  full_name: string;
  passport_id: string | null;
}

export interface DriveEmployeeMonths {
  employee: DriveEmployeeRef;
  months: { month: string; cards: number; sites: string[] }[];
}

export interface DriveEmployeeMonth {
  employee: DriveEmployeeRef;
  month: string;
  cards: DriveCard[];
}

export interface DriveApartmentRef {
  id: string;
  name: string;
  address: string | null;
}

export interface DriveApartment extends DriveApartmentRef {
  is_active: boolean;
  month_count: number;
  file_count: number;
  last_month: string | null;
}

export interface DriveApartmentMonths {
  apartment: DriveApartmentRef;
  months: { month: string; files: number; expenses: number }[];
}

/** A file that arrived in WhatsApp; `uploaded_by` and `created_at` are the message's. */
export interface DriveApartmentFile extends DriveFile {
  summary: string | null;
  amount: number | null;
}

export interface DriveApartmentMonth {
  apartment: DriveApartmentRef;
  month: string;
  expense_count: number;
  expense_total: number;
  folders: { category: string; title: string; files: DriveApartmentFile[] }[];
  /** Added by hand. */
  files: DriveFile[];
}

const LONG = { timeout: 120000 };

export async function getDriveStatus(): Promise<DriveStatus> {
  return (await client.get<Envelope<DriveStatus>>('/drive/status')).data.data;
}

export async function getDriveSites(): Promise<DriveSite[]> {
  return (await client.get<Envelope<DriveSite[]>>('/drive/sites')).data.data;
}

export async function getDriveEmployees(q: string): Promise<{ employees: DriveEmployee[]; total: number; limit: number }> {
  const response = await client.get<Envelope<{ employees: DriveEmployee[]; total: number; limit: number }>>(
    '/drive/employees', { params: q ? { q } : {} },
  );
  return response.data.data;
}

export async function getSiteMonths(siteId: string): Promise<DriveSiteMonths> {
  return (await client.get<Envelope<DriveSiteMonths>>(`/drive/sites/${siteId}/months`)).data.data;
}

export async function getSiteMonth(siteId: string, month: string): Promise<DriveSiteMonth> {
  return (await client.get<Envelope<DriveSiteMonth>>(`/drive/sites/${siteId}/months/${month}`)).data.data;
}

export async function downloadSiteReport(siteId: string, month: string, type: ReportType): Promise<Blob> {
  const response = await client.get(`/drive/sites/${siteId}/months/${month}/reports/${type}`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function downloadSiteMonthZip(siteId: string, month: string): Promise<Blob> {
  const response = await client.get(`/drive/sites/${siteId}/months/${month}/zip`, { responseType: 'blob', timeout: 300000 });
  return response.data as Blob;
}

export async function getEmployeeMonths(employeeId: string): Promise<DriveEmployeeMonths> {
  return (await client.get<Envelope<DriveEmployeeMonths>>(`/drive/employees/${employeeId}/months`)).data.data;
}

export async function getEmployeeMonth(employeeId: string, month: string): Promise<DriveEmployeeMonth> {
  return (await client.get<Envelope<DriveEmployeeMonth>>(`/drive/employees/${employeeId}/months/${month}`)).data.data;
}

export async function downloadEmployeeMonthZip(employeeId: string, month: string): Promise<Blob> {
  const response = await client.get(`/drive/employees/${employeeId}/months/${month}/zip`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function getDriveApartments(): Promise<DriveApartment[]> {
  return (await client.get<Envelope<DriveApartment[]>>('/drive/apartments')).data.data;
}

export async function getApartmentMonths(apartmentId: string): Promise<DriveApartmentMonths> {
  return (await client.get<Envelope<DriveApartmentMonths>>(`/drive/apartments/${apartmentId}/months`)).data.data;
}

export async function getApartmentMonth(apartmentId: string, month: string): Promise<DriveApartmentMonth> {
  return (await client.get<Envelope<DriveApartmentMonth>>(`/drive/apartments/${apartmentId}/months/${month}`)).data.data;
}

/** One apartment's expenses sheet, or every apartment's without an id. */
export async function downloadExpenses(month: string, apartmentId?: string): Promise<Blob> {
  const path = apartmentId ? `/drive/apartments/${apartmentId}/months/${month}/expenses` : `/drive/apartments/expenses/${month}`;
  return (await client.get(path, { responseType: 'blob', ...LONG })).data as Blob;
}

export async function downloadApartmentMonthZip(apartmentId: string, month: string): Promise<Blob> {
  const response = await client.get(`/drive/apartments/${apartmentId}/months/${month}/zip`, { responseType: 'blob', timeout: 300000 });
  return response.data as Blob;
}

export async function getCardFile(cardId: string): Promise<Blob> {
  const response = await client.get(`/drive/cards/${cardId}/file`, { responseType: 'blob', timeout: 60000 });
  return response.data as Blob;
}

export const uploadSiteFile = (siteId: string, month: string, file: File) => uploadFile(`/drive/sites/${siteId}/months/${month}/files`, file);

export const uploadApartmentFile = (apartmentId: string, month: string, file: File) =>
  uploadFile(`/drive/apartments/${apartmentId}/months/${month}/files`, file);

async function uploadFile(path: string, file: File): Promise<DriveFile[]> {
  const form = new FormData();
  form.append('file', file);
  const response = await client.post<Envelope<DriveFile[]>>(path, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
  return response.data.data;
}

export async function downloadDriveFile(fileId: string): Promise<Blob> {
  const response = await client.get(`/drive/files/${fileId}/download`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function deleteDriveFile(fileId: string): Promise<void> {
  await client.delete(`/drive/files/${fileId}`);
}

/** Best-effort message out of an API error (blob responses carry it as JSON text). */
export async function driveErrorMessage(error: unknown, fallback: string): Promise<string> {
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (data instanceof Blob) {
    try {
      return (JSON.parse(await data.text()) as { message?: string }).message || fallback;
    } catch {
      return fallback;
    }
  }
  return (data as { message?: string } | undefined)?.message || fallback;
}
