import client from './client';
import type { ReportType } from './siteReports';

type Envelope<T> = { data: T; message?: string };

export interface VaultStatus {
  enabled: boolean;
  can_view: boolean;
}

export interface VaultSite {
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

export interface VaultEmployee {
  id: string;
  full_name: string;
  passport_id: string | null;
  is_active: boolean;
  site_name: string | null;
  month_count: number;
  card_count: number;
  last_month: string | null;
}

export interface VaultCard {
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

export interface VaultEmployeeGroup {
  employee_id: string | null;
  full_name: string | null;
  passport_id: string | null;
  cards: VaultCard[];
}

export interface VaultFile {
  id: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string | null;
  can_delete: boolean;
  created_at: string;
}

export interface VaultSiteMonths {
  site: { id: string; name: string };
  months: { month: string; cards: number; employees: number; files: number }[];
}

export interface VaultSiteMonth {
  site: { id: string; name: string };
  month: string;
  reports: { type: ReportType; title: string }[];
  employees: VaultEmployeeGroup[];
  files: VaultFile[];
}

export interface VaultEmployeeRef {
  id: string;
  full_name: string;
  passport_id: string | null;
}

export interface VaultEmployeeMonths {
  employee: VaultEmployeeRef;
  months: { month: string; cards: number; sites: string[] }[];
}

export interface VaultEmployeeMonth {
  employee: VaultEmployeeRef;
  month: string;
  cards: VaultCard[];
}

const LONG = { timeout: 120000 };

export async function getVaultStatus(): Promise<VaultStatus> {
  return (await client.get<Envelope<VaultStatus>>('/vault/status')).data.data;
}

export async function getVaultSites(): Promise<VaultSite[]> {
  return (await client.get<Envelope<VaultSite[]>>('/vault/sites')).data.data;
}

export async function getVaultEmployees(q: string): Promise<{ employees: VaultEmployee[]; total: number; limit: number }> {
  const response = await client.get<Envelope<{ employees: VaultEmployee[]; total: number; limit: number }>>(
    '/vault/employees', { params: q ? { q } : {} },
  );
  return response.data.data;
}

export async function getSiteMonths(siteId: string): Promise<VaultSiteMonths> {
  return (await client.get<Envelope<VaultSiteMonths>>(`/vault/sites/${siteId}/months`)).data.data;
}

export async function getSiteMonth(siteId: string, month: string): Promise<VaultSiteMonth> {
  return (await client.get<Envelope<VaultSiteMonth>>(`/vault/sites/${siteId}/months/${month}`)).data.data;
}

export async function downloadSiteReport(siteId: string, month: string, type: ReportType): Promise<Blob> {
  const response = await client.get(`/vault/sites/${siteId}/months/${month}/reports/${type}`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function downloadSiteMonthZip(siteId: string, month: string): Promise<Blob> {
  const response = await client.get(`/vault/sites/${siteId}/months/${month}/zip`, { responseType: 'blob', timeout: 300000 });
  return response.data as Blob;
}

export async function getEmployeeMonths(employeeId: string): Promise<VaultEmployeeMonths> {
  return (await client.get<Envelope<VaultEmployeeMonths>>(`/vault/employees/${employeeId}/months`)).data.data;
}

export async function getEmployeeMonth(employeeId: string, month: string): Promise<VaultEmployeeMonth> {
  return (await client.get<Envelope<VaultEmployeeMonth>>(`/vault/employees/${employeeId}/months/${month}`)).data.data;
}

export async function downloadEmployeeMonthZip(employeeId: string, month: string): Promise<Blob> {
  const response = await client.get(`/vault/employees/${employeeId}/months/${month}/zip`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function getCardFile(cardId: string): Promise<Blob> {
  const response = await client.get(`/vault/cards/${cardId}/file`, { responseType: 'blob', timeout: 60000 });
  return response.data as Blob;
}

export async function uploadSiteFile(siteId: string, month: string, file: File): Promise<VaultFile[]> {
  const form = new FormData();
  form.append('file', file);
  const response = await client.post<Envelope<VaultFile[]>>(`/vault/sites/${siteId}/months/${month}/files`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
  return response.data.data;
}

export async function downloadVaultFile(fileId: string): Promise<Blob> {
  const response = await client.get(`/vault/files/${fileId}/download`, { responseType: 'blob', ...LONG });
  return response.data as Blob;
}

export async function deleteVaultFile(fileId: string): Promise<void> {
  await client.delete(`/vault/files/${fileId}`);
}

/** Best-effort message out of an API error (blob responses carry it as JSON text). */
export async function vaultErrorMessage(error: unknown, fallback: string): Promise<string> {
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
