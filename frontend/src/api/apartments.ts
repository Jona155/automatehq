import client from './client';

type Envelope<T> = { data: T };

export interface ApartmentsStatus {
  enabled: boolean;
  can_view: boolean;
  /** False for operator managers, who only look. */
  can_edit: boolean;
}

export type ApartmentStatus = 'ACTIVE' | 'MAINTENANCE' | 'CLOSED';

export interface ApartmentResident {
  /** The stay's id, not the employee's. */
  id: string;
  employee_id: string;
  full_name: string;
  phone_number: string | null;
  site_id: string | null;
  site_name: string | null;
  employee_is_active: boolean;
  move_in_date: string;
  move_out_date: string | null;
}

export interface Apartment {
  id: string;
  name: string;
  address: string | null;
  landlord_name: string | null;
  landlord_phone: string | null;
  monthly_rent: number | null;
  capacity: number | null;
  status: ApartmentStatus;
  notes: string | null;
  sites: { id: string; site_name: string; is_active: boolean }[];
  residents: ApartmentResident[];
  open_issues: number;
  /** Shekels, this calendar month. */
  month_expenses: number;
}

export interface ApartmentDetails extends Apartment {
  past_residents: ApartmentResident[];
}

export type ApartmentPayload = Partial<Omit<Apartment, 'id' | 'sites' | 'residents' | 'open_issues' | 'month_expenses'>> & { site_ids?: string[] };

export interface MoveConflict {
  employee_id: string;
  full_name: string;
  apartment_id: string;
  apartment_name: string | null;
}

export const getApartmentsStatus = async () =>
  (await client.get<Envelope<ApartmentsStatus>>('/apartments/status')).data.data;

export const getApartments = async () =>
  (await client.get<Envelope<Apartment[]>>('/apartments')).data.data;

export const getApartment = async (id: string) =>
  (await client.get<Envelope<ApartmentDetails>>(`/apartments/${id}`)).data.data;

export const createApartment = async (payload: ApartmentPayload) =>
  (await client.post<Envelope<ApartmentDetails>>('/apartments', payload)).data.data;

export const updateApartment = async (id: string, payload: ApartmentPayload) =>
  (await client.put<Envelope<ApartmentDetails>>(`/apartments/${id}`, payload)).data.data;

export const addResidents = async (
  id: string,
  payload: { employee_ids: string[]; move_in_date: string; confirm_move?: boolean },
) => (await client.post<Envelope<ApartmentDetails>>(`/apartments/${id}/residents`, payload)).data.data;

export const moveOutResident = async (id: string, stayId: string, moveOutDate: string) =>
  (await client.post<Envelope<ApartmentDetails>>(`/apartments/${id}/residents/${stayId}/move-out`, {
    move_out_date: moveOutDate,
  })).data.data;

export const deleteStay = async (id: string, stayId: string) =>
  (await client.delete<Envelope<ApartmentDetails>>(`/apartments/${id}/residents/${stayId}`)).data.data;

// ----- messages from the WhatsApp groups -----

export type ItemCategory = 'EXPENSE' | 'ISSUE' | 'DOCUMENT' | 'UPDATE' | 'OTHER';
export type ItemView = 'review' | 'issues' | 'expenses' | 'all' | 'ignored';

export interface ApartmentItem {
  id: string;
  sent_at: string;
  sender_name: string | null;
  text: string | null;
  media_type: string | null;
  state: 'NEW' | 'REVIEW' | 'FILED' | 'IGNORED';
  /** Why a person has to look at it (REVIEW only). */
  review_reason: string | null;
  category: ItemCategory | null;
  apartment_id: string | null;
  apartment_name: string | null;
  summary: string | null;
  amount: number | null;
  vendor: string | null;
  document_date: string | null;
  /** An issue that was taken care of. */
  done: boolean;
  /** `month` is its folder in the drive, 'YYYY-MM'. */
  file: { name: string; content_type: string; month: string } | null;
}

export interface ItemPage {
  items: ApartmentItem[];
  more: boolean;
  counts: { review: number; issues: number };
}

export type ItemPayload = Partial<
  Pick<ApartmentItem, 'category' | 'apartment_id' | 'summary' | 'amount' | 'vendor' | 'document_date' | 'done'>
>;

export interface ApartmentGroup {
  id: string;
  name: string;
}

export const getItems = async (view: ItemView, apartmentId?: string, before?: string) =>
  (await client.get<Envelope<ItemPage>>('/apartments/items', {
    params: { view, apartment_id: apartmentId, before },
  })).data.data;

export const updateItem = async (id: string, payload: ItemPayload) =>
  (await client.put<Envelope<ApartmentItem>>(`/apartments/items/${id}`, payload)).data.data;

export const getItemFile = async (id: string) =>
  (await client.get(`/apartments/items/${id}/file`, { responseType: 'blob', timeout: 60000 })).data as Blob;

export const getGroups = async () =>
  (await client.get<Envelope<ApartmentGroup[]>>('/apartments/groups')).data.data;

export const getAvailableGroups = async () =>
  (await client.get<Envelope<{ chat_id: string; name: string }[]>>('/apartments/groups/available')).data.data;

export const linkGroup = async (chatId: string) =>
  (await client.post<Envelope<ApartmentGroup[]>>('/apartments/groups', { chat_id: chatId })).data.data;

export const unlinkGroup = async (id: string) =>
  (await client.delete<Envelope<ApartmentGroup[]>>(`/apartments/groups/${id}`)).data.data;
