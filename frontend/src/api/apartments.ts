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
}

export interface ApartmentDetails extends Apartment {
  past_residents: ApartmentResident[];
}

export type ApartmentPayload = Partial<Omit<Apartment, 'id' | 'sites' | 'residents'>> & { site_ids?: string[] };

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
