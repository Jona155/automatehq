import { useEffect, useState } from 'react';
import { getApartmentsStatus, type ApartmentsStatus } from '../api/apartments';
import { useAuth } from '../context/AuthContext';

const OFF: ApartmentsStatus = { enabled: false, can_view: false, can_edit: false };
let cached: { userId: string; status: ApartmentsStatus } | null = null;

/** Whether apartments are on and what the current user may do there. `null` until the server answers. */
export function useApartments(): ApartmentsStatus | null {
  const { user } = useAuth();
  const userId = user?.id ?? '';
  const [status, setStatus] = useState<ApartmentsStatus | null>(() => (cached?.userId === userId ? cached.status : null));

  useEffect(() => {
    if (!userId) return;
    if (cached?.userId === userId) {
      setStatus(cached.status);
      return;
    }
    let cancelled = false;
    getApartmentsStatus()
      .then((value) => {
        cached = { userId, status: value };
        if (!cancelled) setStatus(value);
      })
      .catch(() => {
        if (!cancelled) setStatus(OFF);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  return status;
}
