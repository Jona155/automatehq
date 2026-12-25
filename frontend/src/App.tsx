import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import AnalyticsScorecardPage from './pages/AnalyticsScorecardPage';
import AnalyticsSiteDetailPage from './pages/AnalyticsSiteDetailPage';
import AnalyticsEmployeeDetailPage from './pages/AnalyticsEmployeeDetailPage';
import EmployeesPage from './pages/EmployeesPage';
import SitesPage from './pages/SitesPage';
import ContractorsPage from './pages/ContractorsPage';
import SiteDetailsPage from './pages/SiteDetailsPage';
import SiteReviewPage from './pages/SiteReviewPage';
import SiteReportEditorPage from './pages/SiteReportEditorPage';
import ReportCardsViewerPage from './pages/ReportCardsViewerPage';
import ReportsLandingPage from './pages/ReportsLandingPage';
import UsersPage from './pages/UsersPage';
import EmployeeImportPage from './pages/EmployeeImportPage';
import PublicPortalPage from './pages/PublicPortalPage';
import AdminPortalPage from './pages/AdminPortalPage';
import MissingWorkCardsPage from './pages/MissingWorkCardsPage';
import AbsencesPage from './pages/AbsencesPage';
import UnassignedWorkCardsPage from './pages/UnassignedWorkCardsPage';
import TelegramSettings from './pages/TelegramSettings';
import WhatsAppSettings from './pages/WhatsAppSettings';
import ProtectedRoute from './components/ProtectedRoute';
import TenantGuard from './components/TenantGuard';
import Layout from './components/Layout';
import AdminRoute from './components/AdminRoute';
import StarterRoute from './components/StarterRoute';
import StarterLayout from './components/StarterLayout';
import StarterBusinessesPage from './pages/StarterBusinessesPage';
import DrivePage from './pages/DrivePage';
import ApartmentPage from './pages/ApartmentPage';
import ApartmentsPage from './pages/ApartmentsPage';
import LiveHoursPage from './pages/LiveHoursPage';
import CheckinSettingsPage from './pages/CheckinSettingsPage';

/** Roles that reach the monthly report screens besides ADMIN (read-only there). */
const REPORT_VIEWER_ROLES = ['OPERATOR_MANAGER'] as const;

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/portal/:token" element={<PublicPortalPage />} />
          <Route path="/admin-portal/:businessCode" element={<AdminPortalPage />} />
          
          <Route element={<ProtectedRoute />}>
            {/* Starter (APPLICATION_MANAGER) routes */}
            <Route element={<StarterRoute />}>
              <Route element={<StarterLayout />}>
                <Route path="/starter/businesses" element={<StarterBusinessesPage />} />
              </Route>
            </Route>
            <Route path="/starter" element={<Navigate to="/starter/businesses" replace />} />

            {/* Business-scoped routes */}
            <Route element={<TenantGuard />}>
              {/* Full-window work card viewer, opened in its own tab from the report editor */}
              <Route element={<AdminRoute allowRoles={REPORT_VIEWER_ROLES} />}>
                <Route path="/:businessCode/sites/:siteId/reports/cards" element={<ReportCardsViewerPage />} />
              </Route>
              <Route element={<Layout />}>
                <Route path="/:businessCode/drive" element={<DrivePage />} />
                <Route path="/:businessCode/dashboard" element={<DashboardPage />} />
                <Route path="/:businessCode/analytics" element={<AnalyticsScorecardPage />} />
                <Route path="/:businessCode/analytics/sites/:siteId" element={<AnalyticsSiteDetailPage />} />
                <Route path="/:businessCode/analytics/sites/:siteId/employees/:employeeId" element={<AnalyticsEmployeeDetailPage />} />
                <Route path="/:businessCode/employees" element={<EmployeesPage />} />
                <Route path="/:businessCode/sites" element={<SitesPage />} />
                <Route path="/:businessCode/contractors" element={<ContractorsPage />} />
                <Route path="/:businessCode/apartments" element={<ApartmentsPage />} />
                <Route path="/:businessCode/apartments/:apartmentId" element={<ApartmentPage />} />
                <Route path="/:businessCode/sites/:siteId" element={<SiteDetailsPage />} />
                <Route path="/:businessCode/sites/:siteId/review" element={<SiteReviewPage />} />
                {/* Monthly reports: admins edit, operator managers only look (the
                    server enforces the same split). */}
                <Route element={<AdminRoute allowRoles={REPORT_VIEWER_ROLES} />}>
                  <Route path="/:businessCode/sites/:siteId/reports" element={<SiteReportEditorPage />} />
                  <Route path="/:businessCode/reports" element={<ReportsLandingPage />} />
                  {/* Live hours from the daily check-ins: same split as the reports. */}
                  <Route path="/:businessCode/live-hours" element={<LiveHoursPage />} />
                </Route>
                <Route path="/:businessCode/missing-work-cards" element={<MissingWorkCardsPage />} />
                <Route path="/:businessCode/absences" element={<AbsencesPage />} />
                <Route path="/:businessCode/unassigned-work-cards" element={<UnassignedWorkCardsPage />} />
                <Route path="/:businessCode/settings/telegram" element={<TelegramSettings />} />
                <Route path="/:businessCode/settings/whatsapp" element={<WhatsAppSettings />} />
                <Route element={<AdminRoute />}>
                  <Route path="/:businessCode/users" element={<UsersPage />} />
                  <Route path="/:businessCode/settings/checkins" element={<CheckinSettingsPage />} />
                  <Route path="/:businessCode/employee-imports" element={<EmployeeImportPage />} />
                </Route>
              </Route>
            </Route>
            <Route path="/" element={<Navigate to="/login" replace />} />
          </Route>
          
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
