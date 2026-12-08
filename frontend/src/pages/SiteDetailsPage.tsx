import { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import type { Site, Employee, User } from '../types';
import { downloadMonthlySummary, downloadSalaryTemplate, getSite, getSites, updateSite, sendSummaryEmail, sendSummaryWhatsapp } from '../api/sites';
import { getEmployees } from '../api/employees';
import { getUsers } from '../api/users';
import { uploadSingleWorkCard } from '../api/workCards';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../hooks/useToast';
import { usePermissions } from '../hooks/usePermissions';
import { useReportEditorEnabled } from '../hooks/useReportEditorEnabled';
import UploadWorkCardModal from '../components/UploadWorkCardModal';
import BatchUploadModal from '../components/BatchUploadModal';
import WorkCardExportModal from '../components/WorkCardExportModal';
import SiteHoursImportModal from '../components/SiteHoursImportModal';
import WorkCardReviewTab from '../components/WorkCardReviewTab';
import MonthlySummaryTab from '../components/MonthlySummaryTab';
import AccessLinksManager from '../components/AccessLinksManager';
import Modal from '../components/Modal';
import Toggle from '../components/Toggle';
import MonthPicker from '../components/MonthPicker';
import { useOnClickOutside } from '../hooks/useOnClickOutside';
import { downloadBlobFile } from '../utils/fileDownload';
import { getDefaultMonth } from '../utils/monthUtils';
import PageBanner from '../components/PageBanner';

type TabType = 'employees' | 'review' | 'summary';

export default function SiteDetailsPage() {
  const { siteId } = useParams<{ businessCode: string; siteId: string }>();
  const { isAuthenticated, user } = useAuth();
  const { isAdmin, canViewReports } = usePermissions();
  const reportEditorEnabled = useReportEditorEnabled();
  const [searchParams, setSearchParams] = useSearchParams();
  const [site, setSite] = useState<Site | null>(null);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingEmployees, setIsLoadingEmployees] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [employeesError, setEmployeesError] = useState<string | null>(null);
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [batchUploadModalOpen, setBatchUploadModalOpen] = useState(false);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [selectedEmployee, setSelectedEmployee] = useState<Employee | null>(null);
  const [activeTab, setActiveTab] = useState<TabType>(() => {
    const tabParam = searchParams.get('tab');
    return (tabParam === 'review' || tabParam === 'summary') ? tabParam : 'employees';
  });
  const [selectedMonth, setSelectedMonth] = useState<string>(() => {
    return searchParams.get('selectedMonth') || getDefaultMonth(user?.business?.default_month_cutoff_day);
  });
  const [settingsModalOpen, setSettingsModalOpen] = useState(false);
  const [responsibleEmployeeId, setResponsibleEmployeeId] = useState<string>('');
  const [fieldManagerId, setFieldManagerId] = useState<string>('');
  const [fieldManagers, setFieldManagers] = useState<User[]>([]);
  const [hourlyTariff, setHourlyTariff] = useState<string>('');
  const [hourlyTariffError, setHourlyTariffError] = useState<string | null>(null);
  const [expectedCards, setExpectedCards] = useState<string>('');
  const [contractorEmails, setContractorEmails] = useState<string[]>([]);
  const [contractorEmailInput, setContractorEmailInput] = useState<string>('');
  const [contractorEmailError, setContractorEmailError] = useState<string | null>(null);
  const [contractorPhoneNumber, setContractorPhoneNumber] = useState<string>('');
  const [isActive, setIsActive] = useState<boolean>(true);
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [whatsappConfirmOpen, setWhatsappConfirmOpen] = useState(false);
  const [whatsappMonth, setWhatsappMonth] = useState<string>(selectedMonth);
  const [isSendingWhatsapp, setIsSendingWhatsapp] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [summaryDownloadOpen, setSummaryDownloadOpen] = useState(false);
  const [summaryDownloadMonth, setSummaryDownloadMonth] = useState<string>(() => getDefaultMonth(user?.business?.default_month_cutoff_day));
  const [isDownloadingSummary, setIsDownloadingSummary] = useState(false);
  const [emailConfirmOpen, setEmailConfirmOpen] = useState(false);
  const [emailMonth, setEmailMonth] = useState<string>(selectedMonth);
  const [isSendingEmail, setIsSendingEmail] = useState(false);
  const [isDownloadingSalaryTemplate, setIsDownloadingSalaryTemplate] = useState(false);
  const [salaryModalOpen, setSalaryModalOpen] = useState(false);
  const [hoursImportOpen, setHoursImportOpen] = useState(false);
  const [reviewKey, setReviewKey] = useState(0);
  const [salaryExportMonth, setSalaryExportMonth] = useState<string>(() => getDefaultMonth(user?.business?.default_month_cutoff_day));
  const [salaryExportSiteId, setSalaryExportSiteId] = useState<string>('');
  const [salarySites, setSalarySites] = useState<Site[]>([]);
  const [salaryModalError, setSalaryModalError] = useState<string | null>(null);
  const actionsRef = useRef<HTMLDivElement | null>(null);
  const navigate = useNavigate();
  const { showToast, ToastContainer } = useToast();


  useEffect(() => {
    if (!isAuthenticated || !siteId) return;

    // Use AbortController to cancel requests on unmount/navigation
    const abortController = new AbortController();

    const fetchData = async () => {
      setIsLoading(true);
      setIsLoadingEmployees(true);

      try {
        // Fetch site and employees in parallel with abort signal
        const [siteResult, employeesResult] = await Promise.allSettled([
          getSite(siteId),
          getEmployees({ site_id: siteId, active: true }),
        ]);

        // Check if aborted before updating state
        if (abortController.signal.aborted) return;

        // Handle site result
        if (siteResult.status === 'fulfilled') {
          setSite(siteResult.value);
          setError(null);
        } else {
          // Don't show error if request was aborted
          if (siteResult.reason?.code !== 'ERR_CANCELED' && siteResult.reason?.code !== 'ERR_NETWORK') {
            console.error('Failed to fetch site:', siteResult.reason);
            setError('שגיאה בטעינת פרטי האתר');
          }
        }
        setIsLoading(false);

        // Handle employees result
        if (employeesResult.status === 'fulfilled') {
          setEmployees(employeesResult.value);
          setEmployeesError(null);
        } else {
          // Don't show error if request was aborted
          if (employeesResult.reason?.code !== 'ERR_CANCELED' && employeesResult.reason?.code !== 'ERR_NETWORK') {
            console.error('Failed to fetch employees:', employeesResult.reason);
            setEmployeesError('שגיאה בטעינת רשימת עובדים');
          }
        }
        setIsLoadingEmployees(false);
      } catch (err) {
        // Ignore errors from aborted requests
        if (abortController.signal.aborted) return;
        console.error('Fetch error:', err);
      }
    };

    fetchData();

    return () => {
      abortController.abort();
    };
  }, [isAuthenticated, siteId]);

  useEffect(() => {
    if (searchParams.get('tab') || searchParams.get('selectedMonth')) {
      setSearchParams({}, { replace: true });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useOnClickOutside(actionsRef, () => setActionsOpen(false), actionsOpen);

  const handleBack = () => {
    navigate(`/${user?.business?.code}/sites`);
  };

  const handleUploadClick = (employee: Employee) => {
    setSelectedEmployee(employee);
    setUploadModalOpen(true);
  };

  const handleUpload = async (employeeId: string, month: string, file: File) => {
    if (!siteId) return;

    try {
      await uploadSingleWorkCard(siteId, employeeId, month, file);
      showToast('כרטיס הנוכחות הועלה בהצלחה', 'success');
      // Optionally refresh the employee list here if needed
    } catch (err: any) {
      const errorMessage = err?.response?.data?.message || 'שגיאה בהעלאת כרטיס הנוכחות';
      showToast(errorMessage, 'error');
      throw err; // Re-throw to let the modal handle it
    }
  };

  const handleOpenSettings = () => {
    setResponsibleEmployeeId(site?.responsible_employee_id || '');
    setFieldManagerId(site?.field_manager_id || '');
    getUsers({ active: true, role: 'FIELD_MANAGER' })
      .then(setFieldManagers)
      .catch((err) => console.error('Failed to fetch field managers:', err));
    setHourlyTariff(site?.hourly_tariff != null ? String(site.hourly_tariff) : '');
    setHourlyTariffError(null);
    setExpectedCards(site?.expected_work_cards_per_month != null ? String(site.expected_work_cards_per_month) : '');
    setContractorEmails(site?.contractor_emails || []);
    setContractorEmailInput('');
    setContractorEmailError(null);
    setContractorPhoneNumber(site?.contractor_phone_number ? `+${site.contractor_phone_number}` : '');
    setIsActive(site?.is_active ?? true);
    setSettingsModalOpen(true);
  };

  const handleSaveSettings = async () => {
    if (!siteId) return;
    if (hourlyTariff !== '' && parseFloat(hourlyTariff) < 0) {
      setHourlyTariffError('התעריף חייב להיות מספר חיובי');
      return;
    }
    setHourlyTariffError(null);
    setIsSavingSettings(true);
    try {
      const payload = {
        responsible_employee_id: responsibleEmployeeId || null,
        field_manager_id: fieldManagerId || null,
        hourly_tariff: hourlyTariff !== '' ? parseFloat(hourlyTariff) : null,
        expected_work_cards_per_month: expectedCards !== '' ? parseInt(expectedCards, 10) : null,
        contractor_emails: contractorEmails.length > 0 ? contractorEmails : null,
        contractor_phone_number: contractorPhoneNumber.trim() ? contractorPhoneNumber.trim() : null,
        is_active: isActive,
      };
      const updated = await updateSite(siteId, payload);
      setSite(updated);
      showToast('ההגדרות נשמרו בהצלחה', 'success');
      setSettingsModalOpen(false);
    } catch (err: any) {
      console.error('Failed to update site settings:', err);
      showToast(err?.response?.data?.message || 'שגיאה בעדכון ההגדרות', 'error');
    } finally {
      setIsSavingSettings(false);
    }
  };

  const handleDownloadSummaryCsv = async (month: string) => {
    if (!siteId || !site) return;
    if (isDownloadingSummary) return;
    setIsDownloadingSummary(true);
    try {
      const blob = await downloadMonthlySummary(siteId, month, {
        approved_only: false,
        include_inactive: false,
      });
      downloadBlobFile(blob, `monthly_summary_${site.site_name}_${month}.xlsx`);
      setSummaryDownloadOpen(false);
    } catch (err: any) {
      console.error('Failed to download summary CSV:', err);
      showToast(err?.response?.data?.message || 'שגיאה בהורדת הסיכום החודשי', 'error');
    } finally {
      setIsDownloadingSummary(false);
    }
  };

  const addContractorEmail = () => {
    const email = contractorEmailInput.trim().toLowerCase();
    if (!email) return;
    if (!/^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$/.test(email)) {
      setContractorEmailError('כתובת מייל לא תקינה');
      return;
    }
    if (contractorEmails.includes(email)) {
      setContractorEmailError('מייל זה כבר קיים');
      return;
    }
    setContractorEmails([...contractorEmails, email]);
    setContractorEmailInput('');
    setContractorEmailError(null);
  };

  const handleSendSummaryEmail = async () => {
    if (!siteId || !site) return;
    setIsSendingEmail(true);
    try {
      await sendSummaryEmail(siteId, emailMonth);
      showToast(`הסיכום נשלח בהצלחה ל-${(site.contractor_emails || []).join(', ')}`, 'success');
    } catch (err: any) {
      showToast(err?.response?.data?.message || 'שגיאה בשליחת המייל', 'error');
    } finally {
      setIsSendingEmail(false);
      setEmailConfirmOpen(false);
    }
  };

  const handleSendSummaryWhatsapp = async () => {
    if (!siteId || !site) return;
    setIsSendingWhatsapp(true);
    try {
      await sendSummaryWhatsapp(siteId, whatsappMonth);
      showToast(`הסיכום נשלח בוואטסאפ למספר +${site.contractor_phone_number}`, 'success');
      setWhatsappConfirmOpen(false);
    } catch (err: any) {
      showToast(err?.response?.data?.message || 'שגיאה בשליחת הוואטסאפ', 'error');
    } finally {
      setIsSendingWhatsapp(false);
    }
  };

  useEffect(() => {
    if (!salaryModalOpen || !isAuthenticated) return;
    let active = true;

    const fetchSalarySites = async () => {
      try {
        const allSites = await getSites({ active: false });
        if (!active) return;
        setSalarySites(allSites);
      } catch (err) {
        if (!active) return;
        console.error('Failed to fetch sites for salary export:', err);
        setSalaryModalError('שגיאה בטעינת רשימת אתרים');
      }
    };

    fetchSalarySites();
    return () => {
      active = false;
    };
  }, [salaryModalOpen, isAuthenticated]);

  const handleOpenSalaryModal = () => {
    setSalaryModalError(null);
    setSalaryExportMonth(selectedMonth);
    setSalaryExportSiteId(siteId || '');
    setSalaryModalOpen(true);
  };

  const handleDownloadSalaryTemplate = async () => {
    if (!salaryExportSiteId) {
      setSalaryModalError('יש לבחור אתר');
      return;
    }
    if (!salaryExportMonth) {
      setSalaryModalError('יש לבחור חודש');
      return;
    }
    if (isDownloadingSalaryTemplate) return;
    setIsDownloadingSalaryTemplate(true);
    setSalaryModalError(null);
    try {
      const selectedSite = salarySites.find((item) => item.id === salaryExportSiteId) || site;
      const blob = await downloadSalaryTemplate(salaryExportSiteId, salaryExportMonth, {
        include_inactive: false,
      });
      downloadBlobFile(
        blob,
        `salary_template_${selectedSite?.site_name || 'site'}_${salaryExportMonth}.xlsx`
      );
      setSalaryModalOpen(false);
    } catch (err: any) {
      console.error('Failed to download salary template:', err);
      showToast(err?.response?.data?.message || '\u05e9\u05d2\u05d9\u05d0\u05d4 \u05d1\u05d4\u05d5\u05e8\u05d3\u05ea \u05ea\u05d1\u05e0\u05d9\u05ea \u05e9\u05db\u05e8', 'error');
    } finally {
      setIsDownloadingSalaryTemplate(false);
    }
  };

  if (isLoading) {
    return (
      <div className="flex flex-col gap-6">
        <div className="p-8 text-center text-slate-500">טוען פרטי אתר...</div>
      </div>
    );
  }

  if (error || !site) {
    return (
      <div className="flex flex-col gap-6">
        <button
          onClick={handleBack}
          className="flex items-center gap-2 text-primary hover:text-primary/80 transition-colors w-fit"
        >
          <span className="material-symbols-outlined">arrow_forward</span>
          <span>חזרה לרשימת אתרים</span>
        </button>
        <div className="p-8 text-center text-red-500">{error || 'אתר לא נמצא'}</div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <ToastContainer />
      {/* Breadcrumb */}
      <button
        onClick={handleBack}
        className="flex items-center gap-2 text-primary hover:text-primary/80 transition-colors w-fit"
      >
        <span className="material-symbols-outlined">arrow_forward</span>
        <span>חזרה לרשימת אתרים</span>
      </button>

      {/* Header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="min-w-0">
          <h2 className="text-[#111518] dark:text-white text-3xl font-bold">{site.site_name}</h2>
          <div className="mt-2 flex flex-wrap items-center gap-2.5">
            <p className="text-[#617989] dark:text-slate-400">קוד אתר: {site.site_code || 'לא הוגדר'}</p>
            {site.contractor_name && (
              <span
                title={site.contractor_name}
                className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700 dark:bg-blue-500/10 dark:text-blue-300"
              >
                <span className="material-symbols-outlined shrink-0 text-base">handshake</span>
                <span className="shrink-0">קבלן:</span>
                <span className="truncate">{site.contractor_name}</span>
              </span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => setBatchUploadModalOpen(true)}
            className="inline-flex items-center gap-2 px-5 py-2.5 bg-primary text-white rounded-lg hover:bg-primary/90 transition-colors font-semibold text-sm shadow-sm"
          >
            <span className="material-symbols-outlined text-lg">cloud_upload</span>
            <span>{"\u05d4\u05e2\u05dc\u05d0\u05d4 \u05de\u05e8\u05d5\u05d1\u05d4"}</span>
          </button>
          {canViewReports && reportEditorEnabled && (
            <button
              data-testid="open-report-editor"
              onClick={() => navigate(`/${user?.business?.code}/sites/${siteId}/reports?type=summary&month=${selectedMonth}`)}
              className="inline-flex items-center gap-2 px-4 py-2.5 border border-primary/40 text-primary bg-primary/5 rounded-lg hover:bg-primary/10 transition-colors font-semibold text-sm"
            >
              <span className="material-symbols-outlined text-lg">table_view</span>
              <span>דוחות חודשיים</span>
            </button>
          )}
        {isAdmin && <div className="relative" ref={actionsRef} dir="rtl">
          <button
            onClick={() => setActionsOpen((prev) => !prev)}
            className="flex items-center gap-2 px-4 py-2 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors font-medium text-sm"
          >
            <span className="material-symbols-outlined text-lg">more_horiz</span>
            <span>{"\u05e4\u05e2\u05d5\u05dc\u05d5\u05ea \u05d1\u05d0\u05ea\u05e8"}</span>
          </button>

          {actionsOpen && (
            <div className="absolute left-0 mt-2 w-56 max-w-[calc(100vw-2rem)] bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg shadow-xl overflow-hidden z-50" dir="rtl">
              <button
                onClick={() => {
                  setActionsOpen(false);
                  handleOpenSettings();
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-lg">settings</span>
                <span>{"\u05d4\u05d2\u05d3\u05e8\u05d5\u05ea \u05d0\u05ea\u05e8"}</span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  setExportModalOpen(true);
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-lg">download</span>
                <span>{"\u05d4\u05d5\u05e8\u05d3\u05ea \u05db\u05e8\u05d8\u05d9\u05e1\u05d9\u05dd"}</span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  setSummaryDownloadMonth(getDefaultMonth(user?.business?.default_month_cutoff_day));
                  setSummaryDownloadOpen(true);
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
                disabled={isDownloadingSummary}
              >
                <span className="material-symbols-outlined text-lg">table_view</span>
                <span>{isDownloadingSummary ? 'מוריד סיכום (XLSX)...' : 'הורדת סיכום (XLSX)'}</span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  const emails = site?.contractor_emails || [];
                  if (emails.length === 0) {
                    showToast('לא הוגדרו כתובות מייל לאתר זה. ניתן להוסיף בהגדרות האתר.', 'error');
                  } else {
                    setEmailMonth(selectedMonth);
                    setEmailConfirmOpen(true);
                  }
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
                disabled={isSendingEmail}
              >
                <span className="material-symbols-outlined text-lg">mail</span>
                <span>{isSendingEmail ? 'שולח סיכום במייל...' : 'שליחת סיכום במייל'}</span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  if (!site?.contractor_phone_number) {
                    showToast('לא הוגדר מספר טלפון לאתר זה. ניתן להוסיף בהגדרות האתר.', 'error');
                  } else {
                    setWhatsappMonth(selectedMonth);
                    setWhatsappConfirmOpen(true);
                  }
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
                disabled={isSendingWhatsapp}
              >
                <span className="material-symbols-outlined text-lg">chat</span>
                <span>{isSendingWhatsapp ? 'שולח סיכום בוואטסאפ...' : 'שליחת סיכום בוואטסאפ'}</span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  handleOpenSalaryModal();
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
                disabled={isDownloadingSalaryTemplate}
              >
                <span className="material-symbols-outlined text-lg">request_quote</span>
                <span>
                  {isDownloadingSalaryTemplate
                    ? '\u05de\u05d5\u05e8\u05d9\u05d3 \u05ea\u05d1\u05e0\u05d9\u05ea \u05e9\u05db\u05e8 \u05dc-wave...'
                    : '\u05d4\u05d5\u05e8\u05d3\u05ea \u05ea\u05d1\u05e0\u05d9\u05ea \u05e9\u05db\u05e8 \u05dc-wave'}
                </span>
              </button>
              <button
                onClick={() => {
                  setActionsOpen(false);
                  setHoursImportOpen(true);
                }}
                className="w-full text-right px-4 py-3 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 transition-colors flex items-center gap-2"
              >
                <span className="material-symbols-outlined text-lg">upload_file</span>
                <span>{"\u05d9\u05d9\u05d1\u05d5\u05d0 \u05e9\u05e2\u05d5\u05ea \u05de-Excel"}</span>
              </button>
            </div>
          )}
        </div>}
        </div>
      </div>

      {/* Page Guide Banner */}
      <PageBanner
        storageKey="site-details"
        title="מדריך לדף האתר"
        icon="lightbulb"
        summary={
          <p>בדף זה ניתן לנהל את האתר, לצפות בעובדים, להעלות כרטיסי עבודה, לסקור את הנתונים שחולצו ולייצא דוחות לשכר.</p>
        }
        details={
          <>
            <p className="font-semibold mb-1">ניווט בין לשוניות:</p>
            <ul className="space-y-1 list-disc list-inside">
              <li><strong>רשימת עובדים</strong> — צפייה בכל עובדי האתר, העלאת כרטיס עבודה לעובד בודד, ויצירת קישורי גישה להעלאה עצמית</li>
              <li><strong>סקירת כרטיסי עבודה</strong> — בדיקה ועריכה של נתוני השעות שחולצו מהכרטיסים, התאמת עובדים, ואישור סופי</li>
              <li><strong>סיכום חודשי</strong> — טבלת סיכום שעות חודשית לכלל העובדים באתר</li>
            </ul>
            <p className="font-semibold mt-3 mb-1">פעולות נוספות:</p>
            <ul className="space-y-1 list-disc list-inside">
              <li><strong>העלאה מרובה</strong> — כפתור ״העלאה מרובה״ מאפשר העלאת מספר כרטיסי עבודה בבת אחת</li>
              <li><strong>הגדרות אתר</strong> — עדכון תעריף שעתי ועובד אחראי (דרך ״פעולות באתר״)</li>
              <li><strong>הורדת כרטיסים</strong> — ייצוא כרטיסי עבודה מאושרים לקובץ</li>
              <li><strong>הורדת סיכום XLSX</strong> — הורדת דוח סיכום חודשי בפורמט XLSX</li>
              <li><strong>תבנית שכר ל-Wave</strong> — הורדת קובץ שכר מוכן לייבוא למערכת Wave</li>
            </ul>
          </>
        }
      />

      {/* Tab Navigation */}
      <div className="bg-white dark:bg-slate-800 rounded-lg border border-slate-200 dark:border-slate-700">
        <div className="flex border-b border-slate-200 dark:border-slate-700">
          <button
            onClick={() => setActiveTab('employees')}
            className={`flex-1 px-6 py-4 font-medium text-sm transition-colors ${
              activeTab === 'employees'
                ? 'text-primary border-b-2 border-primary bg-primary/5'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/50'
            }`}
          >
            רשימת עובדים
          </button>
          <button
            onClick={() => setActiveTab('review')}
            className={`flex-1 px-6 py-4 font-medium text-sm transition-colors ${
              activeTab === 'review'
                ? 'text-primary border-b-2 border-primary bg-primary/5'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/50'
            }`}
          >
            סקירת כרטיסי עבודה
          </button>
          <button
            onClick={() => setActiveTab('summary')}
            className={`flex-1 px-6 py-4 font-medium text-sm transition-colors ${
              activeTab === 'summary'
                ? 'text-primary border-b-2 border-primary bg-primary/5'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/50'
            }`}
          >
            סיכום חודשי
          </button>
        </div>

        {/* Tab Content */}
        {activeTab === 'employees' && (
          <div>
            {/* Employees Table */}
            <div className="px-6 pt-2 pb-4 border-b border-slate-200 dark:border-slate-700">
              <h2 className="text-lg font-bold">רשימת עובדים באתר</h2>
            </div>

            <AccessLinksManager
              siteId={siteId!}
              employees={employees}
              isLoadingEmployees={isLoadingEmployees}
              defaultEmployeeId={site.responsible_employee_id || null}
            />

        {isLoadingEmployees ? (
          <div className="p-8 text-center text-slate-500">טוען רשימת עובדים...</div>
        ) : employeesError ? (
          <div className="p-8 text-center text-red-500">{employeesError}</div>
        ) : employees.length === 0 ? (
          <div className="p-8 text-center text-slate-500">לא נמצאו עובדים באתר זה</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-right">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-900 text-slate-600 dark:text-slate-400 text-sm">
                  <th className="px-6 py-4 font-medium text-center">העלאה</th>
                  <th className="px-6 py-4 font-medium">שם העובד</th>
                  <th className="px-6 py-4 font-medium">מספר דרכון / ת.ז</th>
                  <th className="px-6 py-4 font-medium">מספר טלפון</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-700">
                {employees.map((employee) => (
                  <tr key={employee.id} className="hover:bg-slate-50 dark:hover:bg-slate-900/50 transition-colors">
                    <td className="px-6 py-4">
                      <div className="flex justify-center">
                        <button
                          onClick={() => handleUploadClick(employee)}
                          className="p-2 text-slate-400 hover:text-primary transition-colors rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700"
                          title="העלאת כרטיס נוכחות"
                        >
                          <span className="material-symbols-outlined text-xl">upload</span>
                        </button>
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-full bg-blue-100 dark:bg-blue-900/40 text-blue-600 flex items-center justify-center font-bold text-xs uppercase">
                          {employee.full_name
                            .split(' ')
                            .map(word => word[0])
                            .join('')
                            .slice(0, 2)}
                        </div>
                        <span className="font-medium">{employee.full_name}</span>
                        {site.responsible_employee_id === employee.id && (
                          <span className="ml-2 inline-flex items-center rounded-full bg-emerald-100 text-emerald-700 px-2 py-0.5 text-xs font-semibold">אחראי</span>
                        )}
                      </div>
                    </td>
                    <td className="px-6 py-4 text-slate-600 dark:text-slate-400">
                      {employee.passport_id}
                    </td>
                    <td className="px-6 py-4 text-slate-600 dark:text-slate-400">
                      {employee.phone_number}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

            <div className="px-6 py-4 border-t border-slate-200 dark:border-slate-700 flex items-center justify-between text-sm text-slate-600 dark:text-slate-400">
              <span>מציג {employees.length} עובדים</span>
            </div>
          </div>
        )}

        {activeTab === 'review' && (
          <div className="flex flex-col">
            <WorkCardReviewTab
              key={reviewKey}
              siteId={siteId!}
              selectedMonth={selectedMonth}
              onMonthChange={setSelectedMonth}
              monthStorageKey={`site_details_month_${siteId}`}
              isAdmin={isAdmin}
              isEmbedded={true}
            />
          </div>
        )}

        {activeTab === 'summary' && (
          <div className="min-h-[600px]">
            <MonthlySummaryTab
              siteId={siteId!}
              selectedMonth={selectedMonth}
              onMonthChange={setSelectedMonth}
              monthStorageKey={`site_details_month_${siteId}`}
            />
          </div>
        )}
      </div>


      <Modal
        isOpen={summaryDownloadOpen}
        onClose={() => setSummaryDownloadOpen(false)}
        title="הורדת סיכום חודשי (XLSX)"
        maxWidth="sm"
      >
        <div className="flex flex-col gap-4" dir="rtl">
          <div>
            <label className="block text-sm font-semibold text-slate-700 dark:text-slate-300 mb-3">חודש לייצוא</label>
            <div className="inline-flex">
              <MonthPicker
                value={summaryDownloadMonth}
                onChange={setSummaryDownloadMonth}
                storageKey={`site_summary_download_month_${siteId}`}
              />
            </div>
          </div>
          <div className="flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={() => setSummaryDownloadOpen(false)}
              className="px-4 py-2 text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700 rounded-lg transition-colors font-medium"
              disabled={isDownloadingSummary}
            >
              ביטול
            </button>
            <button
              type="button"
              onClick={() => handleDownloadSummaryCsv(summaryDownloadMonth)}
              disabled={isDownloadingSummary}
              className="px-6 py-2 bg-primary hover:bg-primary/90 text-white rounded-lg transition-colors font-bold shadow-lg shadow-primary/30 disabled:opacity-50"
            >
              {isDownloadingSummary ? 'מוריד...' : 'הורד Excel'}
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={emailConfirmOpen}
        onClose={() => setEmailConfirmOpen(false)}
        title="שליחת סיכום במייל"
        maxWidth="sm"
      >
        <div className="flex flex-col gap-4" dir="rtl">
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">חודש סיכום</label>
            <MonthPicker value={emailMonth} onChange={setEmailMonth} />
          </div>
          <div>
            <p className="text-sm text-slate-600 dark:text-slate-300 mb-2">
              שלח סיכום חודשי עבור <strong>{site?.site_name}</strong> לכתובות:
            </p>
            <div className="flex flex-wrap gap-2">
              {(site?.contractor_emails || []).map((email) => (
                <span
                  key={email}
                  className="inline-flex items-center px-3 py-1 text-sm bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300 rounded-full"
                >
                  {email}
                </span>
              ))}
            </div>
          </div>
          <div className="flex gap-2 justify-end mt-2">
            <button
              onClick={() => setEmailConfirmOpen(false)}
              className="px-4 py-2 text-sm text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors"
              disabled={isSendingEmail}
            >
              ביטול
            </button>
            <button
              onClick={handleSendSummaryEmail}
              className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors disabled:opacity-50"
              disabled={isSendingEmail}
            >
              {isSendingEmail ? 'שולח...' : 'שלח'}
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={whatsappConfirmOpen}
        onClose={() => setWhatsappConfirmOpen(false)}
        title="שליחת סיכום בוואטסאפ"
        maxWidth="sm"
      >
        <div className="flex flex-col gap-4" dir="rtl">
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-1">חודש סיכום</label>
            <MonthPicker value={whatsappMonth} onChange={setWhatsappMonth} />
          </div>
          <div>
            <p className="text-sm text-slate-600 dark:text-slate-300 mb-2">
              שלח סיכום חודשי עבור <strong>{site?.site_name}</strong> למספר:
            </p>
            {site?.contractor_phone_number && (
              <span
                className="inline-flex items-center px-3 py-1 text-sm bg-green-50 dark:bg-green-900/30 text-green-700 dark:text-green-300 rounded-full"
                dir="ltr"
              >
                +{site.contractor_phone_number}
              </span>
            )}
          </div>
          <div className="flex gap-2 justify-end mt-2">
            <button
              onClick={() => setWhatsappConfirmOpen(false)}
              className="px-4 py-2 text-sm text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors"
              disabled={isSendingWhatsapp}
            >
              ביטול
            </button>
            <button
              onClick={handleSendSummaryWhatsapp}
              className="px-4 py-2 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700 transition-colors disabled:opacity-50"
              disabled={isSendingWhatsapp}
            >
              {isSendingWhatsapp ? 'שולח...' : 'שלח'}
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={salaryModalOpen}
        onClose={() => setSalaryModalOpen(false)}
        title={"\u05d4\u05d5\u05e8\u05d3\u05ea \u05ea\u05d1\u05e0\u05d9\u05ea \u05e9\u05db\u05e8 \u05dc-wave"}
        maxWidth="sm"
      >
        <div className="flex flex-col gap-4" dir="rtl">
          {salaryModalError && !isDownloadingSalaryTemplate && (
            <div className="p-3 bg-red-50 text-red-600 text-sm rounded-lg border border-red-100">
              {salaryModalError}
            </div>
          )}
          {isDownloadingSalaryTemplate ? (
            <div className="p-4 text-sm text-slate-600 dark:text-slate-300">
              {"\u05de\u05db\u05d9\u05df \u05e7\u05d5\u05d1\u05e5 \u05e9\u05db\u05e8..."}
            </div>
          ) : (
            <>
              <div>
                <label className="block text-sm font-semibold text-slate-700 dark:text-slate-300 mb-2">
                  {"\u05d0\u05ea\u05e8"}
                </label>
                <select
                  className="w-full px-3 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
                  value={salaryExportSiteId}
                  onChange={(event) => setSalaryExportSiteId(event.target.value)}
                >
                  {salarySites.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.site_name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 dark:text-slate-300 mb-3">
                  {"\u05d7\u05d5\u05d3\u05e9 \u05dc\u05d9\u05d9\u05e6\u05d5\u05d0"}
                </label>
                <div className="inline-flex">
                  <MonthPicker
                    value={salaryExportMonth}
                    onChange={setSalaryExportMonth}
                    storageKey={`site_salary_export_month_${siteId}`}
                  />
                </div>
              </div>
              <div className="flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setSalaryModalOpen(false)}
                  className="px-4 py-2 text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700 rounded-lg transition-colors font-medium"
                  disabled={isDownloadingSalaryTemplate}
                >
                  {"\u05d1\u05d9\u05d8\u05d5\u05dc"}
                </button>
                <button
                  type="button"
                  onClick={handleDownloadSalaryTemplate}
                  disabled={isDownloadingSalaryTemplate}
                  className="px-6 py-2 bg-primary hover:bg-primary/90 text-white rounded-lg transition-colors font-bold shadow-lg shadow-primary/30 disabled:opacity-50"
                >
                  {"\u05d4\u05d5\u05e8\u05d3 \u05ea\u05d1\u05e0\u05d9\u05ea \u05e9\u05db\u05e8 \u05dc-wave"}
                </button>
              </div>
            </>
          )}
        </div>
      </Modal>

      {/* Site Settings Modal */}
      <Modal
        isOpen={settingsModalOpen}
        onClose={() => setSettingsModalOpen(false)}
        title="הגדרות אתר"
        maxWidth="sm"
      >
        <div className="flex flex-col gap-4">
          <div className="flex items-start justify-between gap-4 p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700">
            <div className="flex-1">
              <div className="text-sm font-medium text-slate-700 dark:text-slate-300">סטטוס אתר</div>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                אתר שאינו פעיל לא ייספר בדוחות לוח הבקרה. הנתונים הקיימים יישמרו וניתן להפעיל את האתר מחדש בכל עת.
              </p>
            </div>
            <Toggle checked={isActive} onChange={setIsActive} aria-label="סטטוס אתר" />
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">עובד אחראי</label>
            <select
              className="w-full px-3 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
              value={responsibleEmployeeId}
              onChange={(event) => setResponsibleEmployeeId(event.target.value)}
              disabled={isLoadingEmployees}
            >
              <option value="">ללא אחראי</option>
              {employees
                .filter((employee) => employee.is_active)
                .map((employee) => (
                  <option key={employee.id} value={employee.id}>
                    {employee.full_name}
                  </option>
                ))}
            </select>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">העובד האחראי יהיה ברירת המחדל ליצירת קישורי גישה להעלאת כרטיסים.</p>
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">מנהל שטח</label>
            <select
              className="w-full px-3 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
              value={fieldManagerId}
              onChange={(event) => setFieldManagerId(event.target.value)}
            >
              <option value="">ללא מנהל שטח</option>
              {fieldManagers.map((manager) => (
                <option key={manager.id} value={manager.id}>
                  {manager.full_name}
                </option>
              ))}
            </select>
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">מנהל השטח האחראי על אתר זה.</p>
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">תעריף לשעה</label>
            <div className="relative flex items-center">
              <input
                type="number"
                min="0"
                step="0.01"
                value={hourlyTariff}
                onChange={(e) => { setHourlyTariff(e.target.value); setHourlyTariffError(null); }}
                className="w-full pl-4 pr-8 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
                placeholder="0.00"
                dir="ltr"
              />
              <span className="absolute right-3 text-slate-500 dark:text-slate-400 text-sm">₪</span>
            </div>
            {hourlyTariffError && (
              <p className="mt-1 text-xs text-red-500">{hourlyTariffError}</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">
              כרטיסי עבודה צפויים לעובד בחודש
            </label>
            <input
              type="number"
              min="1"
              max="10"
              step="1"
              value={expectedCards}
              onChange={(e) => setExpectedCards(e.target.value)}
              className="w-full px-4 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
              placeholder="ברירת מחדל של העסק"
              dir="ltr"
            />
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              השאירו ריק כדי להשתמש בברירת המחדל של העסק. משפיע על חישוב כרטיסים חסרים.
            </p>
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">מיילים של קבלן האתר</label>
            <div className="flex gap-2">
              <input
                type="email"
                value={contractorEmailInput}
                onChange={(e) => { setContractorEmailInput(e.target.value); setContractorEmailError(null); }}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addContractorEmail(); } }}
                className="flex-1 px-3 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
                placeholder="example@email.com"
                dir="ltr"
              />
              <button
                type="button"
                onClick={addContractorEmail}
                className="px-3 py-2 bg-primary hover:bg-primary/90 text-white rounded-lg transition-colors font-medium text-sm"
              >
                הוסף
              </button>
            </div>
            {contractorEmailError && (
              <p className="mt-1 text-xs text-red-500">{contractorEmailError}</p>
            )}
            {contractorEmails.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {contractorEmails.map((email) => (
                  <span
                    key={email}
                    className="inline-flex items-center gap-1 px-2 py-1 bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-300 rounded-full text-sm"
                  >
                    <span dir="ltr">{email}</span>
                    <button
                      type="button"
                      onClick={() => setContractorEmails(contractorEmails.filter((e) => e !== email))}
                      className="text-slate-400 hover:text-red-500 transition-colors"
                    >
                      &times;
                    </button>
                  </span>
                ))}
              </div>
            )}
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">כתובות מייל של קבלן האתר לשליחת דוחות חודשיים. ניתן להוסיף מספר כתובות.</p>
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300 mb-2">מספר טלפון של קבלן האתר</label>
            <input
              type="tel"
              value={contractorPhoneNumber}
              onChange={(e) => setContractorPhoneNumber(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-800 text-slate-900 dark:text-white"
              placeholder="050-123-4567"
              dir="ltr"
            />
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">מספר הטלפון בוואטסאפ לשליחת דוח הסיכום החודשי. מספר ישראלי או בפורמט בינלאומי (+).</p>
          </div>

          <div className="flex justify-end gap-3">
            <button
              onClick={() => setSettingsModalOpen(false)}
              className="px-4 py-2 text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700 rounded-lg transition-colors font-medium"
              disabled={isSavingSettings}
            >ביטול</button>
            <button
              onClick={handleSaveSettings}
              className="px-6 py-2 bg-primary hover:bg-primary/90 text-white rounded-lg transition-colors font-bold shadow-lg shadow-primary/30 disabled:opacity-50"
              disabled={isSavingSettings}
            >
              {isSavingSettings ? 'שומר...' : 'שמור'}
            </button>
          </div>
        </div>
      </Modal>

      {/* Upload Modal */}
      {selectedEmployee && (
        <UploadWorkCardModal
          isOpen={uploadModalOpen}
          onClose={() => setUploadModalOpen(false)}
          employee={selectedEmployee}
          siteId={siteId!}
          onUpload={handleUpload}
        />
      )}

      {/* Batch Upload Modal */}
      <BatchUploadModal
        isOpen={batchUploadModalOpen}
        onClose={() => setBatchUploadModalOpen(false)}
        siteId={siteId!}
        siteName={site.site_name}
        onUploadComplete={() => {
          showToast('הקבצים הועלו בהצלחה והועברו לעיבוד', 'success');
        }}
      />

      <WorkCardExportModal
        isOpen={exportModalOpen}
        onClose={() => setExportModalOpen(false)}
        mode="site"
        siteId={siteId!}
        siteName={site.site_name}
        employees={employees}
      />

      <SiteHoursImportModal
        isOpen={hoursImportOpen}
        onClose={() => setHoursImportOpen(false)}
        siteId={siteId!}
        selectedMonth={selectedMonth}
        onSuccess={() => {
          setReviewKey((k) => k + 1);
          showToast('השעות עודכנו בהצלחה', 'success');
        }}
      />
    </div>
  );
}
