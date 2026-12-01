import { useEffect, useState } from 'react';
import { getHubStatus, type HubStatus } from '../api/payrollHub';
import { useAuth } from '../context/AuthContext';

const OFF: HubStatus = { enabled: false, can_view: false, can_release: false };
let cached: { userId: string; status: HubStatus } | null = null;

/** What the payroll hub lets the current user do (all false until the server answers). */
export function usePayrollHub(): HubStatus {
  const { user } = useAuth();
  const userId = user?.id ?? '';
  const [status, setStatus] = useState<HubStatus>(() => (cached && cached.userId === userId ? cached.status : OFF));

  useEffect(() => {
    if (!userId) return;
    if (cached && cached.userId === userId) {
      setStatus(cached.status);
      return;
    }
    let cancelled = false;
    getHubStatus()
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
