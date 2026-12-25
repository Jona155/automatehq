import { useEffect, useState } from 'react';
import { getDriveStatus, type DriveStatus } from '../api/drive';
import { useAuth } from '../context/AuthContext';

const OFF: DriveStatus = { enabled: false, can_view: false, can_see_reports: false, can_edit: false, can_see_apartments: false };
let cached: { userId: string; status: DriveStatus } | null = null;

/** Whether the drive is on and the current user may open it (false until the server answers). */
export function useDrive(): DriveStatus {
  const { user } = useAuth();
  const userId = user?.id ?? '';
  const [status, setStatus] = useState<DriveStatus>(() => (cached && cached.userId === userId ? cached.status : OFF));

  useEffect(() => {
    if (!userId) return;
    if (cached && cached.userId === userId) {
      setStatus(cached.status);
      return;
    }
    let cancelled = false;
    getDriveStatus()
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
