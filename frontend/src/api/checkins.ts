import type { MultiSiteHours } from '../types';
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

export type CheckinLanguage = 'en' | 'si';

export interface CheckinSettings {
  mode: CheckinMode;
  dry_run: boolean;
  /** 'HH:MM', Israel time. With a morning question, the time of the evening one. */
  ask_time: string;
  /** Two questions a day: the start in the morning, the finish at ask_time. */
  morning_enabled: boolean;
  /** 'HH:MM', Israel time */
  morning_ask_time: string;
  /** Minutes before an unanswered question is asked once more; 0 = no reminder. */
  reminder_minutes: number;
  /** Morning only: ask about a sick day when the reminder goes unanswered too. */
  sick_question: boolean;
  /** The language of the messages employees receive. */
  language: CheckinLanguage;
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
  employees: number;
  reachable: number;
  /** The latest day questions went out: asked and answered at this site; null when none were. */
  last_day: { asked: number; answered: number } | null;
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
  usage: { month: string; messages: number; cap: number; per_employee_per_day: number };
  /** The exact messages the saved settings send, in order. */
  message_preview: { key: string; text: string }[];
  not_reachable: CheckinEmployeeDecision[];
  /** Today (Israel time): employees of the sites that are on, and how many will be asked. */
  today: { date: string; working_day: boolean; employees: number; to_ask: number };
  /** The latest day before today on which questions went out; null when none did. */
  last_day: { date: string; asked: number; answered: number } | null;
  /** Days of this month waiting for an admin's decision. */
  needs_review: number;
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

export type CheckinSiteUpdate = Partial<Pick<CheckinSite, 'enabled'>>;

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

// --- live hours -----------------------------------------------------------------
export type LiveCellState =
  | 'SELF' | 'APPROVED' | 'MATCH' | 'DIFFERENT' | 'REPORT_ONLY'
  | 'NO_ANSWER' | 'WAITING' | 'NEEDS_REVIEW' | 'NOT_SENT' | 'OTHER_SITE' | 'PARTIAL';

export interface LiveSelfValue {
  from_time: string | null;
  to_time: string | null;
  hours: number | null;
  /** SICK / VACATION / NOT_WORKED */
  status: string | null;
  state: 'CONFIRMED' | 'NEEDS_REVIEW' | 'APPROVED';
  /** What the employee wrote. */
  text: string | null;
  edited_by_admin: boolean;
}

export interface LiveCell {
  day: number;
  state: LiveCellState;
  self?: LiveSelfValue;
  /** What the Summary report shows for this day. */
  report?: { hours: number | null; status: string | null };
}

export interface LiveEmployeeRow {
  employee_id: string;
  full_name: string;
  passport_id: string | null;
  is_active: boolean;
  paused: boolean;
  self_hours: number;
  report_hours: number;
  /** Hours per site by the reports, when the employee worked at more than one site this month. */
  multi_site_hours?: MultiSiteHours | null;
  cells: LiveCell[];
}

export interface LiveAlert {
  employee_id: string;
  full_name: string;
  kind: 'MISSING_DAYS' | 'LONG_DAY' | 'MONTH_HOURS' | 'NOT_ANSWERING';
  count?: number;
  days?: number[];
  hours?: number;
  /** MONTH_HOURS only, when part of ``hours`` was reported at other sites: this site's share. */
  site_hours?: number;
}

export interface LiveMonth {
  site: { id: string; name: string };
  month: string;
  days_in_month: number;
  today: string;
  /** Python weekday (Monday=0) of each day of the month. */
  weekdays: number[];
  work_weekdays: number[];
  reports_available: boolean;
  employees: LiveEmployeeRow[];
  counts: Record<LiveCellState, number>;
  tiles: {
    asked_today: number;
    answered_today: number;
    self_hours: number;
    employees_with_alerts: number;
    to_decide: number;
  };
  alerts: LiveAlert[];
  review: { employee_id: string; full_name: string; day: number; text: string | null }[];
  thresholds: { daily_hours: number; monthly_hours: number; missing_days: number };
  status_labels: Record<string, string>;
  can_edit: boolean;
}

export interface LiveDayUpdate {
  site_id: string;
  employee_id: string;
  /** YYYY-MM-DD */
  date: string;
  from_time?: string;
  to_time?: string;
  day_status?: string;
  clear?: boolean;
}

export async function getLiveSites(): Promise<{ id: string; name: string }[]> {
  return (await client.get<Envelope<{ sites: { id: string; name: string }[] }>>('/checkins/live/sites')).data.data.sites;
}

export async function getLiveMonth(siteId: string, month: string): Promise<LiveMonth> {
  return (await client.get<Envelope<LiveMonth>>('/checkins/live', { params: { site_id: siteId, month } })).data.data;
}

export async function setLiveDay(update: LiveDayUpdate): Promise<LiveMonth> {
  return (await client.put<Envelope<LiveMonth>>('/checkins/live/day', update)).data.data;
}
