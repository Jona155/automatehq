import { useAuth } from '../context/AuthContext';

export function usePermissions() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';
  const isOperatorManager = user?.role === 'OPERATOR_MANAGER';
  const isApplicationManager = user?.role === 'APPLICATION_MANAGER';

  const isFieldManager = user?.role === 'FIELD_MANAGER';
  const isAccountant = user?.role === 'ACCOUNTANT';

  return {
    isAdmin,
    isOperatorManager,
    isFieldManager,
    isAccountant,
    isApplicationManager,
    canUpload: !isAccountant,
    canEditHours: isAdmin,
    canApprove: isAdmin,
    canDelete: isAdmin,
    canExport: isAdmin,
    canManageSites: isAdmin,
    canManageContractors: isAdmin,
    canManageEmployees: isAdmin,
    canManageUsers: isAdmin,
    canImportEmployees: isAdmin,
    canManageAccessLinks: isAdmin || isOperatorManager,
    canTriggerExtraction: isAdmin,
    // Monthly reports (preview + editor): an operator manager may look, not change.
    canViewReports: isAdmin || isOperatorManager,
    canEditReports: isAdmin,
  };
}
