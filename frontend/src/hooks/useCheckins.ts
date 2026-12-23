import { useEffect, useState } from 'react';
import { getCheckinStatus, type CheckinStatus } from '../api/checkins';
import { useAuth } from '../context/AuthContext';

const OFF: CheckinStatus = { enabled: false, can_configure: false, can_view: false, can_edit: false };

/** Whether check-ins are on and what the current user may do with them (all false until the server answers). */
export function useCheckins(): CheckinStatus {
  const { user } = useAuth();
  const userId = user?.id ?? '';
  const [status, setStatus] = useState<CheckinStatus>(OFF);

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    getCheckinStatus()
      .then((value) => {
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
