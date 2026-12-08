"""Site report preview & editing API.

Lets an admin open a site's Summary or Salary report for a month, correct
per-day values, attach report notes and save. A saved value is written into the
employee's work card day entries (see
``services/sites/report_adjustments_service.py``), so the review screen,
analytics, the missing-cards view and every report export show the same data.

Who may do what:
  * ``ADMIN`` reads and writes.
  * ``OPERATOR_MANAGER`` reads only: the preview loads, every write returns 403.
    The payload says so in ``can_edit``, which the editor uses to drop its
    editing controls; the check that matters is the one on each write route.

Shares the ``/api/sites`` prefix with the sites blueprint.
"""
import logging
from datetime import datetime
from uuid import UUID

from flask import Blueprint, g, request

from ..auth_utils import role_required, token_required
from ..repositories.site_repository import SiteRepository
from ..services.sites import report_adjustments_service as svc
from ..services.sites.report_model import REPORT_TYPES
from .utils import api_response

logger = logging.getLogger(__name__)

site_reports_bp = Blueprint('site_reports', __name__, url_prefix='/api/sites')
site_repo = SiteRepository()

# Reading a report and changing one are separate permissions.
REPORT_VIEW_ROLES = ('ADMIN', 'OPERATOR_MANAGER')
REPORT_EDIT_ROLES = ('ADMIN',)


def _disabled_response():
    return api_response(status_code=404, message="Report editor is not enabled", error="Not Found")


def _resolve(site_id, report_type, raw_month):
    """Return (site, month, error_response)."""
    if report_type not in REPORT_TYPES:
        return None, None, api_response(status_code=404, message="Unknown report type", error="Not Found")
    site = site_repo.get_by_id(site_id)
    if not site or site.business_id != g.business_id:
        return None, None, api_response(status_code=404, message="Site not found", error="Not Found")
    if not raw_month:
        return None, None, api_response(status_code=400, message="processing_month is required", error="Bad Request")
    try:
        month = datetime.strptime(raw_month, '%Y-%m-%d').date().replace(day=1)
    except (TypeError, ValueError):
        return None, None, api_response(status_code=400, message="Invalid date format. Use YYYY-MM-DD", error="Bad Request")
    return site, month, None


@site_reports_bp.route('/report-editor/status', methods=['GET'])
@token_required
def report_editor_status():
    return api_response(data={'enabled': svc.is_enabled()})


@site_reports_bp.route('/<uuid:site_id>/reports/<report_type>', methods=['GET'])
@token_required
@role_required(*REPORT_VIEW_ROLES)
def get_site_report(site_id, report_type):
    if not svc.is_enabled():
        return _disabled_response()
    site, month, error = _resolve(site_id, report_type, request.args.get('processing_month'))
    if error:
        return error
    try:
        payload = svc.build_report_payload(
            site, month, report_type, g.business_id,
            show_other_site_names=request.args.get('show_other_site_names', 'false').lower() == 'true',
        )
    except FileNotFoundError as e:
        logger.exception("Report template missing for site %s", site_id)
        return api_response(status_code=500, message="תבנית הדוח לא נמצאה", error=str(e))
    except Exception as e:
        logger.exception("Failed to build report preview for site %s", site_id)
        return api_response(status_code=500, message="שגיאה בטעינת הדוח", error=str(e))
    payload['can_edit'] = g.current_user.role in REPORT_EDIT_ROLES
    return api_response(data=payload)


@site_reports_bp.route('/<uuid:site_id>/reports/<report_type>', methods=['PUT'])
@token_required
@role_required(*REPORT_EDIT_ROLES)
def save_site_report(site_id, report_type):
    if not svc.is_enabled():
        return _disabled_response()
    data = request.get_json(silent=True) or {}
    site, month, error = _resolve(site_id, report_type, data.get('processing_month'))
    if error:
        return error
    base_revision = data.get('base_revision')
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        return api_response(status_code=400, message="base_revision is required", error="Bad Request")

    try:
        saved = svc.save_report_changes(
            business_id=g.business_id,
            site=site,
            month=month,
            report_type=report_type,
            base_revision=base_revision,
            cells=data.get('cells') or [],
            notes=data.get('notes') or [],
            user_id=g.current_user.id,
        )
    except svc.ReportConflict as e:
        return api_response(
            status_code=409,
            message="הדוח עודכן על ידי משתמש אחר מאז שנפתח. השינויים שלך לא נשמרו.",
            error="Conflict",
            data={'current_revision': e.current_revision},
        )
    except svc.ReportValidationError as e:
        # Say what actually went wrong: a value changed elsewhere and a day that
        # belongs to another site are not "invalid values" the user mistyped.
        reasons = {item.get('message') for item in e.errors}
        stale = svc.STALE_VALUE_MESSAGE in reasons
        if reasons == {svc.STALE_VALUE_MESSAGE}:
            message = ("ערכים בדוח שונו במקום אחר במערכת מאז שהדוח נפתח. "
                       "דבר לא נשמר — טענו את הגרסה העדכנית ונסו שוב.")
        elif reasons == {svc.OTHER_SITE_DAY_MESSAGE}:
            message = ("חלק מהימים רשומים לעובד באתר אחר. כדי לערוך אותם כאן יש להעביר אותם "
                       "קודם לאתר הזה. דבר לא נשמר.")
        elif stale:
            message = ("חלק מהערכים שונו במקום אחר במערכת מאז שהדוח נפתח, וחלק אינם תקינים. "
                       "דבר לא נשמר.")
        else:
            message = "חלק מהערכים אינם תקינים. דבר לא נשמר."
        return api_response(
            status_code=422,
            message=message,
            error="Validation Error",
            data={'errors': e.errors, 'stale': stale},
        )
    except Exception as e:
        logger.exception("Failed to save report changes for site %s", site_id)
        return api_response(status_code=500, message="שגיאה בשמירת הדוח", error=str(e))

    try:
        payload = svc.build_report_payload(
            site, month, report_type, g.business_id,
            show_other_site_names=data.get('show_other_site_names') is True,
        )
    except Exception as e:
        logger.exception("Saved, but failed to rebuild report preview for site %s", site_id)
        return api_response(status_code=500, message="השינויים נשמרו אך טעינת הדוח נכשלה", error=str(e))
    # Employees with no work card whose days were just filled got a manual card.
    payload['created_manual_cards'] = saved['created_manual_cards']
    return api_response(data=payload, message="השינויים נשמרו")


@site_reports_bp.route('/<uuid:site_id>/reports/<report_type>/move-days', methods=['POST'])
@token_required
@role_required(*REPORT_EDIT_ROLES)
def move_site_report_days(site_id, report_type):
    """Change which site employee-days count toward (hours and status are kept).

    Body: {processing_month, base_revision, target_site_id, days: [{employee_id, day}]}
    """
    if not svc.is_enabled():
        return _disabled_response()
    data = request.get_json(silent=True) or {}
    site, month, error = _resolve(site_id, report_type, data.get('processing_month'))
    if error:
        return error
    base_revision = data.get('base_revision')
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        return api_response(status_code=400, message="base_revision is required", error="Bad Request")
    try:
        target_site = site_repo.get_by_id(UUID(str(data.get('target_site_id'))))
    except (ValueError, AttributeError, TypeError):
        target_site = None
    if not target_site or target_site.business_id != g.business_id:
        return api_response(status_code=404, message="אתר היעד לא נמצא", error="Not Found")

    try:
        moved = svc.move_report_days(
            business_id=g.business_id,
            site=site,
            month=month,
            base_revision=base_revision,
            days=data.get('days'),
            target_site=target_site,
            user_id=g.current_user.id,
        )
    except svc.ReportConflict as e:
        return api_response(
            status_code=409,
            message="הדוח עודכן על ידי משתמש אחר מאז שנפתח. הימים לא הועברו.",
            error="Conflict",
            data={'current_revision': e.current_revision},
        )
    except svc.ReportValidationError as e:
        return api_response(
            status_code=422,
            message="לא ניתן להעביר את הימים שנבחרו. דבר לא השתנה.",
            error="Validation Error",
            data={'errors': e.errors},
        )
    except Exception as e:
        logger.exception("Failed to move report days for site %s", site_id)
        return api_response(status_code=500, message="שגיאה בהעברת הימים", error=str(e))

    try:
        payload = svc.build_report_payload(
            site, month, report_type, g.business_id,
            show_other_site_names=data.get('show_other_site_names') is True,
        )
    except Exception as e:
        logger.exception("Moved days, but failed to rebuild report preview for site %s", site_id)
        return api_response(status_code=500, message="הימים הועברו אך טעינת הדוח נכשלה", error=str(e))
    payload['moved_days'] = moved['moved']
    payload['skipped_days'] = moved['skipped']
    return api_response(data=payload, message="הימים הועברו")


@site_reports_bp.route('/<uuid:site_id>/reports/<report_type>/approve-employee', methods=['POST'])
@token_required
@role_required(*REPORT_EDIT_ROLES)
def approve_report_employee(site_id, report_type):
    """Approve an employee's month exactly as the report shows it.

    Body: {processing_month, base_revision, employee_id}
    """
    if not svc.is_enabled():
        return _disabled_response()
    data = request.get_json(silent=True) or {}
    site, month, error = _resolve(site_id, report_type, data.get('processing_month'))
    if error:
        return error
    base_revision = data.get('base_revision')
    if isinstance(base_revision, bool) or not isinstance(base_revision, int):
        return api_response(status_code=400, message="base_revision is required", error="Bad Request")
    try:
        employee_id = UUID(str(data.get('employee_id')))
    except (ValueError, TypeError):
        return api_response(status_code=400, message="employee_id is required", error="Bad Request")

    try:
        approved = svc.approve_employee_month(
            business_id=g.business_id,
            site=site,
            month=month,
            base_revision=base_revision,
            employee_id=employee_id,
            user_id=g.current_user.id,
            report_type=report_type,
        )
    except svc.ReportConflict as e:
        return api_response(
            status_code=409,
            message="הדוח עודכן מאז שנפתח. יש לרענן את הדוח ולאשר שוב.",
            error="Conflict",
            data={'current_revision': e.current_revision},
        )
    except svc.ReportValidationError as e:
        message = e.errors[0].get('message') if e.errors else None
        return api_response(
            status_code=422,
            message=message or "לא ניתן לאשר את העובד",
            error="Validation Error",
            data={'errors': e.errors},
        )
    except Exception as e:
        logger.exception("Failed to approve employee %s from report of site %s", employee_id, site_id)
        return api_response(status_code=500, message="שגיאה באישור הכרטיס. דבר לא אושר.", error=str(e))

    try:
        payload = svc.build_report_payload(
            site, month, report_type, g.business_id,
            show_other_site_names=data.get('show_other_site_names') is True,
        )
    except Exception as e:
        logger.exception("Approved, but failed to rebuild report preview for site %s", site_id)
        return api_response(status_code=500, message="הכרטיס אושר אך טעינת הדוח נכשלה", error=str(e))
    payload['approved_card_id'] = approved['approved_card_id']
    payload['superseded_cards'] = approved['superseded']
    return api_response(data=payload, message="כרטיסי העובד אושרו")
