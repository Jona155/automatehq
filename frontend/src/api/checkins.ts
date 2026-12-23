import client from './client';

type Envelope<T> = { data: T; message?: string };

export interface CheckinStatus {
  /** The feature flag (CHECKINS_ENABLED). */
  enabled: boolean;
  /** Admins: may open the settings page. */
  can_configure: boolean;
  /** At least one site has check-ins on and the user may see live hours. */
  can_view: boolean;
  can_edit: boolean;
}

export type CheckinMode = 'OFF' | 'SELECTED_SITES' | 'ALL_SITES';

export interface CheckinSettings {
  mode: CheckinMode;
  dry_run: boolean;
  /** 'HH:MM', Israel time */
  ask_time: string;
  /** Python weekday numbers: Monday=0 … Sunday=6 */
  work_weekdays: number[];
  missing_days_threshold: number;
  daily_hours_threshold: number;
  monthly_hours_threshold: number;
  monthly_message_cap: number;
  channel: 'LISTENER' | 'TWILIO';
}

export interface CheckinSite {
  id: string;
  name: string;
  /** Whether check-ins run for this site under the current mode. */
  on: boolean;
  /** The site's own switch; null when it was never set. */
  enabled: boolean | null;
  ask_time: string | null;
  employees: number;
  reachable: number;
}

export type CheckinAction = 'ASK' | 'NO_PHONE' | 'SHARED_PHONE' | 'PAUSED' | 'NOT_WORKING' | 'CAP';

export interface CheckinEmployeeDecision {
  employee_id: string;
  full_name: string;
  site_id: string;
  ask_time: string;
  action: CheckinAction;
  prompt?: { status: string; dry_run: boolean; skip_reason: string | null; last_error: string | null } | null;
}

export interface CheckinSettingsPayload {
  settings: CheckinSettings;
  sites: CheckinSite[];
  usage: { month: string; messages: number; cap: number };
  not_reachable: CheckinEmployeeDecision[];
}

export interface CheckinPreview {
  date: string;
  mode: CheckinMode;
  dry_run: boolean;
  working_day: boolean;
  to_ask: number;
  employees: CheckinEmployeeDecision[];
}

export interface CheckinReply {
  id: string;
  employee_id: string | null;
  full_name: string | null;
  work_date: string | null;
  received_at: string | null;
  event_type: 'message' | 'edit' | 'delete' | 'reaction';
  media_type: string | null;
  text: string | null;
  outcome: string | null;
  why: string | null;
  recorded: {
    state: 'CONFIRMED' | 'NEEDS_REVIEW' | 'APPROVED';
    from_time: string | null;
    to_time: string | null;
    total_hours: number | null;
    day_status: string | null;
  } | null;
}

export async function getCheckinReplies(): Promise<CheckinReply[]> {
  return (await client.get<Envelope<{ replies: CheckinReply[] }>>('/checkins/replies')).data.data.replies;
}

export type CheckinSiteUpdate = Partial<Pick<CheckinSite, 'enabled' | 'ask_time'>>;

export async function getCheckinStatus(): Promise<CheckinStatus> {
  return (await client.get<Envelope<CheckinStatus>>('/checkins/status')).data.data;
}

export async function getCheckinSettings(): Promise<CheckinSettingsPayload> {
  return (await client.get<Envelope<CheckinSettingsPayload>>('/checkins/settings')).data.data;
}

export async function updateCheckinSettings(settings: Partial<CheckinSettings>): Promise<CheckinSettingsPayload> {
  return (await client.put<Envelope<CheckinSettingsPayload>>('/checkins/settings', settings)).data.data;
}

export async function updateCheckinSite(siteId: string, update: CheckinSiteUpdate): Promise<CheckinSettingsPayload> {
  return (await client.put<Envelope<CheckinSettingsPayload>>(`/checkins/sites/${siteId}`, update)).data.data;
}

export async function getCheckinPreview(date?: string): Promise<CheckinPreview> {
  return (await client.get<Envelope<CheckinPreview>>('/checkins/preview', { params: date ? { date } : {} })).data.data;
}

export async function setCheckinEmployeePaused(employeeId: string, paused: boolean): Promise<CheckinSettingsPayload> {
  const action = paused ? 'pause' : 'resume';
  return (await client.post<Envelope<CheckinSettingsPayload>>(`/checkins/employees/${employeeId}/${action}`)).data.data;
}
