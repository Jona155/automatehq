import { Navigate, Outlet, useParams } from 'react-router-dom';
import { usePermissions } from '../hooks/usePermissions';
import { useAuth } from '../context/AuthContext';
import type { User } from '../types';

interface AdminRouteProps {
  /**
   * Roles admitted besides ADMIN / APPLICATION_MANAGER, for a screen an admin
   * edits and someone else may only look at (the report editor, for one). What
   * they may do once inside is the page's business — and the server's.
   */
  allowRoles?: readonly User['role'][];
}

export default function AdminRoute({ allowRoles }: AdminRouteProps = {}) {
  const { isAdmin, isApplicationManager } = usePermissions();
  const { user } = useAuth();
  const { businessCode } = useParams();

  const allowed = isAdmin || isApplicationManager
    || Boolean(user?.role && allowRoles?.includes(user.role));

  if (!allowed) {
    return <Navigate to={`/${businessCode}/dashboard`} replace />;
  }

  return <Outlet />;
}
