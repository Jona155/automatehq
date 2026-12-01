import { useEffect, useRef, useState } from 'react';
import { getWorkCardFile, getWorkCards } from '../../api/workCards';
import type { WorkCard } from '../../types';

export const REVIEW_STATUS_LABELS: Record<WorkCard['review_status'], string> = {
  APPROVED: 'אושר',
  NEEDS_REVIEW: 'ממתין לסקירה',
  NEEDS_ASSIGNMENT: 'ממתין לשיוך',
  REJECTED: 'נדחה',
};

export const REVIEW_STATUS_CLASSES: Record<WorkCard['review_status'], string> = {
  APPROVED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  NEEDS_REVIEW: 'bg-amber-50 text-amber-800 border-amber-200',
  NEEDS_ASSIGNMENT: 'bg-slate-50 text-slate-600 border-slate-200',
  REJECTED: 'bg-red-50 text-red-700 border-red-200',
};

/**
 * The order the report itself picks a card in (hours_matrix_service): approved
 * first, then the newest. The first card is the one the report's hours come from.
 */
export function sortCardsLikeReport(cards: WorkCard[]): WorkCard[] {
  return [...cards].sort((a, b) => {
    const approved = Number(b.review_status === 'APPROVED') - Number(a.review_status === 'APPROVED');
    if (approved) return approved;
    const created = (b.created_at ?? '').localeCompare(a.created_at ?? '');
    if (created) return created;
    return b.id.localeCompare(a.id);
  });
}

export interface CardEmployee {
  id: string;
  full_name: string;
  passport_id: string | null;
}

export interface SiteMonthCards {
  status: 'loading' | 'ready' | 'error';
  byEmployee: Map<string, WorkCard[]>;
  /** Employees with at least one card, by name. */
  employees: CardEmployee[];
}

const EMPTY: SiteMonthCards = { status: 'loading', byEmployee: new Map(), employees: [] };

/**
 * Every work card filed under a site for a month, grouped per employee. The
 * viewer tab uses it for its employee picker; the cards actually shown come
 * from ``useEmployeeMonthCards``, which is not limited to one site.
 */
export function useSiteMonthCards(
  siteId: string, month: string, enabled = true, version: string | number = 0,
): SiteMonthCards {
  const [state, setState] = useState<SiteMonthCards>(EMPTY);
  // A reload of the same sheet keeps showing the cards it has instead of
  // flashing the spinner; another site, month or reopening starts clean.
  const loadedKey = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled || !siteId || !month) {
      loadedKey.current = null;
      return undefined;
    }
    let cancelled = false;
    const key = `${siteId}|${month}`;
    if (loadedKey.current !== key) {
      loadedKey.current = key;
      setState(EMPTY);
    }
    getWorkCards({ site_id: siteId, processing_month: month, include_employee: true })
      .then((cards) => {
        if (cancelled) return;
        const grouped = new Map<string, WorkCard[]>();
        const employees = new Map<string, CardEmployee>();
        for (const card of cards) {
          if (!card.employee_id) continue;
          grouped.set(card.employee_id, [...(grouped.get(card.employee_id) ?? []), card]);
          if (card.employee && !employees.has(card.employee_id)) {
            employees.set(card.employee_id, {
              id: card.employee_id,
              full_name: card.employee.full_name,
              passport_id: card.employee.passport_id ?? null,
            });
          }
        }
        grouped.forEach((list, id) => grouped.set(id, sortCardsLikeReport(list)));
        setState({
          status: 'ready',
          byEmployee: grouped,
          employees: [...employees.values()].sort((a, b) => a.full_name.localeCompare(b.full_name, 'he')),
        });
      })
      .catch(() => {
        if (!cancelled) setState({ ...EMPTY, status: 'error' });
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, month, enabled, version]);

  return state;
}

export interface EmployeeMonthCards {
  status: 'loading' | 'ready' | 'error';
  /** In report order: the first card is the one the report's hours come from. */
  cards: WorkCard[];
}

const NO_CARDS: WorkCard[] = [];

/**
 * An employee's work cards for a month across every site, in report order,
 * each with its ``site``. The report picks an employee's card regardless of
 * the site it was uploaded under (an employee who changed site keeps the card
 * at the old one), so the cards beside the report must not be limited to the
 * report's site either.
 *
 * Loaded per employee and remembered, so going back to an employee is instant.
 * Change ``version`` after something that may have created, approved or
 * changed a card: remembered cards stay on screen while they are reloaded.
 */
export function useEmployeeMonthCards(
  employeeId: string | null | undefined, month: string, enabled = true, version: string | number = 0,
): EmployeeMonthCards {
  const cache = useRef<{ month: string; byEmployee: Map<string, { version: string | number; cards: WorkCard[] }> }>(
    { month, byEmployee: new Map() },
  );
  if (cache.current.month !== month) cache.current = { month, byEmployee: new Map() };

  const key = employeeId && month ? `${employeeId}|${month}` : '';
  const [state, setState] = useState<EmployeeMonthCards & { key: string }>({ key: '', status: 'loading', cards: NO_CARDS });

  useEffect(() => {
    if (!enabled || !employeeId || !month) return undefined;
    const store = cache.current.byEmployee;
    const known = store.get(employeeId);
    if (known?.version === version) {
      setState({ key, status: 'ready', cards: known.cards });
      return undefined;
    }
    setState(known ? { key, status: 'ready', cards: known.cards } : { key, status: 'loading', cards: NO_CARDS });
    let cancelled = false;
    getWorkCards({ employee_id: employeeId, processing_month: month, include_site: true, include_employee: true })
      .then((cards) => {
        const sorted = sortCardsLikeReport(cards.filter((card) => card.employee_id === employeeId));
        store.set(employeeId, { version, cards: sorted });
        if (!cancelled) setState({ key, status: 'ready', cards: sorted });
      })
      .catch(() => {
        if (!cancelled) setState({ key, status: 'error', cards: NO_CARDS });
      });
    return () => {
      cancelled = true;
    };
  }, [employeeId, month, enabled, version, key]);

  if (!key) return { status: 'ready', cards: NO_CARDS };
  // The employee just changed and the effect has not run yet: never show the
  // previous employee's cards under the new name.
  if (state.key !== key) {
    const known = cache.current.byEmployee.get(employeeId as string);
    return known ? { status: 'ready', cards: known.cards } : { status: 'loading', cards: NO_CARDS };
  }
  return state;
}

export type CardImageState = { status: 'loading' } | { status: 'ready'; src: string } | { status: 'error' };

/**
 * Loads every card image of an employee at once (object URLs: the file
 * endpoint needs the auth header), so the thumbnails and the big viewer share
 * one download per card and switching between cards is instant.
 */
export function useWorkCardImages(cardIds: string[]): Record<string, CardImageState> {
  const [images, setImages] = useState<Record<string, CardImageState>>({});
  const signature = cardIds.join(',');

  useEffect(() => {
    const ids = signature ? signature.split(',') : [];
    let cancelled = false;
    const urls: string[] = [];
    setImages(Object.fromEntries(ids.map((id) => [id, { status: 'loading' } as CardImageState])));
    ids.forEach((id) => {
      getWorkCardFile(id)
        .then((blob) => {
          const url = URL.createObjectURL(blob);
          if (cancelled) {
            URL.revokeObjectURL(url);
            return;
          }
          urls.push(url);
          setImages((prev) => ({ ...prev, [id]: { status: 'ready', src: url } }));
        })
        .catch(() => {
          if (!cancelled) setImages((prev) => ({ ...prev, [id]: { status: 'error' } }));
        });
    });
    return () => {
      cancelled = true;
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [signature]);

  return images;
}

// --- editor <-> viewer tab sync ---

/**
 * The report editor tells a work card viewer in another tab which employee is
 * selected, so the viewer can sit on a second screen and follow along.
 */
export type CardsSyncMessage =
  | {
    type: 'focus';
    siteId: string;
    month: string;
    employee: CardEmployee | null;
  }
  /** Sent by an editor that just opened, so live viewers announce themselves. */
  | { type: 'ping' }
  /** Sent by a viewer asking the editor for the current selection. */
  | { type: 'request-focus' }
  | { type: 'viewer-open'; viewerId: string }
  | { type: 'viewer-closed'; viewerId: string };

export function openCardsChannel(businessCode: string): BroadcastChannel | null {
  if (typeof BroadcastChannel === 'undefined' || !businessCode) return null;
  return new BroadcastChannel(`automatehq:report-cards:${businessCode}`);
}

export const viewerWindowName = (businessCode: string) => `automatehq-report-cards-${businessCode}`;

export function viewerUrl(businessCode: string, siteId: string, month: string, employeeId?: string | null) {
  const params = new URLSearchParams({ month });
  if (employeeId) params.set('employee', employeeId);
  return `/${businessCode}/sites/${siteId}/reports/cards?${params.toString()}`;
}
