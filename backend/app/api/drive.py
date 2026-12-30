"""Drive API: the organization's drive for payroll material.

Browse by site (site › months › reports, work cards, files) or by employee
(employee › months › work cards, files). Everything but the added files is live.

Who sees what:
  * ADMIN, ACCOUNTANT — every site, with the Summary/Salary reports. The
    ``ACCOUNTANT`` role can reach this blueprint and ``/api/auth`` only (see
    ``auth_utils.token_required``).
  * FIELD_MANAGER — only their own sites (``Site.field_manager_id``), and the
    employees, cards and files of those sites; no reports.
  * OPERATOR_MANAGER — every site, view only: browse and download reports,
    cards, files and ZIPs, but no uploads or deletes. Reports are theirs to
    read here because they are theirs to read on the reports screen too (see
    ``api/site_reports.REPORT_VIEW_ROLES``); what they may not do, there or
    here, is change anything.
"""
import logging
from functools import wraps
from io import BytesIO

from flask import Blueprint, g, request, send_file

from ..auth_utils import role_required, token_required
from ..models.sites import Site
from ..services import drive_service as drive
from .utils import api_response

logger = logging.getLogger(__name__)

drive_bp = Blueprint('drive', __name__, url_prefix='/api/drive')

DRIVE_ROLES = ('ADMIN', 'ACCOUNTANT', 'FIELD_MANAGER', 'OPERATOR_MANAGER')
NO_REPORT_ROLES = ('FIELD_MANAGER',)
READ_ONLY_ROLES = ('OPERATOR_MANAGER',)


def _scope():
    """What the caller may see; a field manager is limited to their own sites,
    an operator manager may only look."""
    if g.current_user.role == 'OPERATOR_MANAGER':
        return drive.Scope(can_edit=False)
    if g.current_user.role == 'FIELD_MANAGER':
        site_ids = [
            row[0] for row in Site.query.with_entities(Site.id).filter(
                Site.business_id == g.business_id, Site.field_manager_id == g.current_user.id,
            ).all()
        ]
        return drive.Scope(site_ids=site_ids, reports=False)
    return drive.FULL


def _guarded(fn):
    """Feature flag, then DriveError -> response."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not drive.is_enabled():
            return api_response(status_code=404, message='The drive is not enabled', error='Not Found')
        try:
            return fn(*args, **kwargs)
        except drive.DriveError as exc:
            return api_response(status_code=exc.status_code, message=exc.message, error=exc.message)
    return wrapper


def _route(rule, methods=('GET',)):
    """A drive endpoint: authenticated, drive roles only, flag + errors handled."""
    def decorator(fn):
        return drive_bp.route(rule, methods=list(methods))(token_required(role_required(*DRIVE_ROLES)(_guarded(fn))))
    return decorator


@drive_bp.route('/status', methods=['GET'])
@token_required
def status():
    role = g.current_user.role
    can_view = drive.is_enabled() and role in DRIVE_ROLES
    return api_response(data={
        'enabled': drive.is_enabled(),
        'can_view': can_view,
        'can_see_reports': can_view and role not in NO_REPORT_ROLES,
        'can_edit': can_view and role not in READ_ONLY_ROLES,
    })


@_route('/sites')
def sites():
    return api_response(data=drive.list_sites(g.business_id, _scope()))


@_route('/employees')
def employees():
    found, total = drive.list_employees(g.business_id, request.args.get('q'), scope=_scope())
    return api_response(data={'employees': found, 'total': total, 'limit': drive.EMPLOYEE_LIST_LIMIT})


@_route('/sites/<uuid:site_id>/months')
def site_months(site_id):
    return api_response(data=drive.site_months(g.business_id, site_id, _scope()))


@_route('/sites/<uuid:site_id>/months/<month>')
def site_month(site_id, month):
    return api_response(data=drive.site_month(g.business_id, site_id, drive.parse_month(month), g.current_user, _scope()))


@_route('/sites/<uuid:site_id>/months/<month>/reports/<report_type>')
def site_report(site_id, month, report_type):
    data, filename = drive.build_report(g.business_id, site_id, drive.parse_month(month), report_type, _scope())
    return send_file(BytesIO(data), mimetype=drive.XLSX_MIME, as_attachment=True, download_name=filename)


@_route('/sites/<uuid:site_id>/months/<month>/zip')
def site_month_zip(site_id, month):
    buffer, filename = drive.site_month_zip(g.business_id, site_id, drive.parse_month(month), _scope())
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name=filename)


def _uploaded():
    """The file of an upload request, as ``drive.add_file`` takes it."""
    upload = request.files.get('file')
    if upload is None:
        raise drive.DriveError('לא נבחר קובץ')
    return {
        'file_name': upload.filename, 'content_type': upload.mimetype, 'data': upload.read(),
        'kind': request.form.get('kind'),
    }


@_route('/sites/<uuid:site_id>/months/<month>/files', methods=('POST',))
def upload_file(site_id, month):
    parsed = drive.parse_month(month)
    drive.add_file(g.business_id, site_id, parsed, g.current_user, scope=_scope(), **_uploaded())
    return api_response(
        status_code=201, message='הקובץ נוסף לתיקייה',
        data=drive.list_files(g.business_id, site_id, parsed, g.current_user, _scope()),
    )


@_route('/employees/<uuid:employee_id>/months')
def employee_months(employee_id):
    return api_response(data=drive.employee_months(g.business_id, employee_id, _scope()))


@_route('/employees/<uuid:employee_id>/months/<month>')
def employee_month(employee_id, month):
    return api_response(data=drive.employee_month(
        g.business_id, employee_id, drive.parse_month(month), g.current_user, _scope(),
    ))


@_route('/employees/<uuid:employee_id>/months/<month>/files', methods=('POST',))
def upload_employee_file(employee_id, month):
    parsed = drive.parse_month(month)
    drive.add_employee_file(
        g.business_id, employee_id, parsed, g.current_user,
        site_id=request.form.get('site_id'), scope=_scope(), **_uploaded(),
    )
    return api_response(
        status_code=201, message='הקובץ נוסף לתיקייה',
        data=drive.employee_month(g.business_id, employee_id, parsed, g.current_user, _scope())['files'],
    )


@_route('/employees/<uuid:employee_id>/months/<month>/zip')
def employee_month_zip(employee_id, month):
    buffer, filename = drive.employee_month_zip(g.business_id, employee_id, drive.parse_month(month), _scope())
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name=filename)


@_route('/cards/<uuid:card_id>/file')
def card_file(card_id):
    card, file = drive.card_file(g.business_id, card_id, _scope())
    response = send_file(
        BytesIO(file.image_bytes),
        mimetype=file.content_type or 'application/octet-stream',
        as_attachment=request.args.get('download') == '1',
        download_name=file.file_name or card.original_filename or str(card.id),
    )
    response.headers['Cache-Control'] = 'private, max-age=86400'
    return response


@_route('/files/<uuid:file_id>/download')
def download_file(file_id):
    item = drive.get_file(g.business_id, file_id, _scope())
    return send_file(BytesIO(item.data), mimetype=item.content_type, as_attachment=True, download_name=item.file_name)


@_route('/files/<uuid:file_id>', methods=('DELETE',))
def remove_file(file_id):
    drive.delete_file(g.business_id, file_id, g.current_user, _scope())
    return api_response(message='הקובץ נמחק')
