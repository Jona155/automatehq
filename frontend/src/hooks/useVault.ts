import { useEffect, useState } from 'react';
import { getVaultStatus, type VaultStatus } from '../api/vault';
import { useAuth } from '../context/AuthContext';

const OFF: VaultStatus = { enabled: false, can_view: false };
let cached: { userId: string; status: VaultStatus } | null = null;

/** Whether the vault is on and the current user may open it (false until the server answers). */
export function useVault(): VaultStatus {
  const { user } = useAuth();
  const userId = user?.id ?? '';
  const [status, setStatus] = useState<VaultStatus>(() => (cached && cached.userId === userId ? cached.status : OFF));

  useEffect(() => {
    if (!userId) return;
    if (cached && cached.userId === userId) {
      setStatus(cached.status);
      return;
    }
    let cancelled = false;
    getVaultStatus()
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
