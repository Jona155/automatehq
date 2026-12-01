"""Payroll hub API: the payroll accountant's workspace.

An admin releases a site-month to payroll (freezing its Summary and Salary
reports); the accountant reads the released reports, the site's work cards and
the notes left about the site, downloads everything, and sends reports to the
contractor. The ``ACCOUNTANT`` role can reach this blueprint and ``/api/auth``
only (see ``auth_utils.token_required``).
"""
import logging
from io import BytesIO
from uuid import UUID

from flask import Blueprint, g, request, send_file

from ..auth_utils import role_required, token_required
from ..repositories.business_repository import BusinessRepository
from ..services import payroll_hub_service as hub
from ..services.email_service import send_email_with_attachments
from ..services.whatsapp_listener_client import WhatsAppListenerClient
from .utils import api_response

logger = logging.getLogger(__name__)

payroll_hub_bp = Blueprint('payroll_hub', __name__, url_prefix='/api/payroll-hub')

HUB_ROLES = ('ADMIN', 'ACCOUNTANT')


def _is_accountant():
    return g.current_user.role == 'ACCOUNTANT'


def _error(exc):
    return api_response(status_code=exc.status_code, message=exc.message, error=exc.message)


def _guarded(fn):
    """Common wrapper: feature flag, then HubError -> response."""
    def wrapper(*args, **kwargs):
        if not hub.is_enabled():
            return api_response(status_code=404, message='Payroll hub is not enabled', error='Not Found')
        try:
            return fn(*args, **kwargs)
        except hub.HubError as exc:
            return _error(exc)
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


def _month_arg():
    raw = request.args.get('processing_month')
    if raw is None and request.is_json:
        raw = (request.get_json(silent=True) or {}).get('processing_month')
    return hub.parse_month(raw)


def _require_visible(site_id, month):
    """The accountant only sees released site-months."""
    if _is_accountant() and hub.current_release(site_id, month) is None:
        raise hub.HubError('הדוח של אתר זה טרם שוחרר לשכר לחודש זה', 404)


def _reply_client():
    """Listener client for reading replies: short timeout, so a listener that is
    down never holds up the page."""
    client = WhatsAppListenerClient.from_env()
    if client is not None:
        client.timeout = 5
    return client


def _parse_uuid(raw, label):
    try:
        return UUID(str(raw))
    except (TypeError, ValueError):
        raise hub.HubError(f'Invalid {label}') from None


@payroll_hub_bp.route('/status', methods=['GET'])
@token_required
def status():
    role = g.current_user.role
    enabled = hub.is_enabled()
    return api_response(data={
        'enabled': enabled,
        'can_view': enabled and role in HUB_ROLES,
        'can_release': enabled and role == 'ADMIN',
    })


@payroll_hub_bp.route('/months', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def months():
    return api_response(data=hub.released_months(g.business_id))


@payroll_hub_bp.route('/overview', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def overview():
    month = _month_arg()
    released_only = _is_accountant() or request.args.get('released_only', 'false').lower() == 'true'
    return api_response(data=hub.overview(business_id=g.business_id, month=month, released_only=released_only))


@payroll_hub_bp.route('/sites/<uuid:site_id>', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def site_detail(site_id):
    month = _month_arg()
    site = hub._site_or_404(g.business_id, site_id)
    _require_visible(site.id, month)
    hub.sync_site_replies(business_id=g.business_id, site=site, client=_reply_client())
    release = hub.current_release(site.id, month)
    employees = []
    if release is not None and release.summary_model:
        employees = release.summary_model.get('employees', [])
    elif release is not None and release.salary_model:
        employees = release.salary_model.get('employees', [])
    return api_response(data={
        'site': {
            'id': str(site.id),
            'name': site.site_name,
            'code': site.site_code,
            'hourly_tariff': float(site.hourly_tariff) if site.hourly_tariff is not None else None,
        },
        'processing_month': month.isoformat(),
        'release': hub._release_meta(release),
        'history': hub.release_history(site.id, month),
        'contacts': hub.site_contacts(site),
        'employees': [{'id': e['id'], 'full_name': e['full_name'], 'passport_id': e.get('passport_id')} for e in employees],
        'notes': hub.list_notes(business_id=g.business_id, site_id=site.id, month=month,
                                current_user_id=g.current_user.id),
        'messages': hub.list_messages(business_id=g.business_id, site_id=site.id, month=month),
        'cards': hub.card_tree(business_id=g.business_id, site_id=site.id, month=month),
        'files': hub.list_files(business_id=g.business_id, month=month, site_id=site.id, current_user=g.current_user),
    })


def _version_arg():
    raw = request.args.get('version')
    if raw in (None, ''):
        return None
    try:
        return int(raw)
    except ValueError:
        raise hub.HubError('Invalid version') from None


@payroll_hub_bp.route('/sites/<uuid:site_id>/reports/<report_type>', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def released_report(site_id, report_type):
    month = _month_arg()
    _require_visible(site_id, month)
    release, model, _, filename = hub.released_report(
        business_id=g.business_id, site_id=site_id, month=month, report_type=report_type, version=_version_arg(),
    )
    if _is_accountant() and release.withdrawn_at is not None:
        raise hub.HubError('גרסה זו בוטלה', 404)
    return api_response(data={
        'release': hub._release_meta(release),
        'report_type': report_type,
        'filename': filename,
        'model': model,
    })


@payroll_hub_bp.route('/sites/<uuid:site_id>/reports/<report_type>/download', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def download_report(site_id, report_type):
    month = _month_arg()
    _require_visible(site_id, month)
    release, _, xlsx, filename = hub.released_report(
        business_id=g.business_id, site_id=site_id, month=month, report_type=report_type, version=_version_arg(),
    )
    if _is_accountant() and release.withdrawn_at is not None:
        raise hub.HubError('גרסה זו בוטלה', 404)
    return send_file(BytesIO(xlsx), mimetype=hub.XLSX_MIME, as_attachment=True, download_name=filename)


@payroll_hub_bp.route('/cards/<uuid:card_id>/file', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def card_file(card_id):
    card, file = hub.card_file(business_id=g.business_id, card_id=card_id)
    if _is_accountant():
        if card.site_id is None or card.review_status == 'REJECTED':
            raise hub.HubError('Work card not found', 404)
        _require_visible(card.site_id, card.processing_month)
    response = send_file(
        BytesIO(file.image_bytes),
        mimetype=file.content_type or 'application/octet-stream',
        as_attachment=request.args.get('download') == '1',
        download_name=file.file_name or card.original_filename or f'{card.id}',
    )
    response.headers['Cache-Control'] = 'private, max-age=86400'
    return response


@payroll_hub_bp.route('/download', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def download_zip():
    month = _month_arg()
    raw_ids = request.args.get('site_ids', '')
    if raw_ids.strip():
        site_ids = [_parse_uuid(item.strip(), 'site_id') for item in raw_ids.split(',') if item.strip()]
    else:
        site_ids = list(hub._released_site_ids(g.business_id, month).keys())
    include_cards = request.args.get('include_cards', 'true').lower() != 'false'
    buffer = hub.build_zip(
        business_id=g.business_id, month=month, site_ids=site_ids, include_cards=include_cards,
        include_month_files=not raw_ids.strip(),
    )
    name = f"payroll_{hub.month_label(month)}.zip" if len(site_ids) != 1 else f"payroll_{hub.month_label(month)}_{site_ids[0]}.zip"
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name=name)


# --- releasing (admin) ---------------------------------------------------------

@payroll_hub_bp.route('/sites/<uuid:site_id>/release-status', methods=['GET'])
@token_required
@role_required('ADMIN')
@_guarded
def get_release_status(site_id):
    month = _month_arg()
    return api_response(data=hub.release_status(business_id=g.business_id, site_id=site_id, month=month))


@payroll_hub_bp.route('/sites/<uuid:site_id>/release', methods=['POST'])
@token_required
@role_required('ADMIN')
@_guarded
def release(site_id):
    month = _month_arg()
    data = request.get_json(silent=True) or {}
    created = hub.release_site_month(
        business_id=g.business_id, site_id=site_id, month=month, user_id=g.current_user.id, note=data.get('note'),
    )
    return api_response(
        data=hub.release_status(business_id=g.business_id, site_id=site_id, month=month),
        message=f'הדוחות שוחררו לשכר (גרסה {created.version})',
    )


@payroll_hub_bp.route('/sites/<uuid:site_id>/withdraw', methods=['POST'])
@token_required
@role_required('ADMIN')
@_guarded
def withdraw(site_id):
    month = _month_arg()
    hub.withdraw_release(business_id=g.business_id, site_id=site_id, month=month, user_id=g.current_user.id)
    return api_response(
        data=hub.release_status(business_id=g.business_id, site_id=site_id, month=month),
        message='השחרור בוטל',
    )


# --- notes -----------------------------------------------------------------------

@payroll_hub_bp.route('/sites/<uuid:site_id>/notes', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def get_notes(site_id):
    month = _month_arg()
    site = hub._site_or_404(g.business_id, site_id)
    _require_visible(site.id, month)
    return api_response(data=hub.list_notes(
        business_id=g.business_id, site_id=site.id, month=month, current_user_id=g.current_user.id,
    ))


@payroll_hub_bp.route('/sites/<uuid:site_id>/notes', methods=['POST'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def post_note(site_id):
    month = _month_arg()
    _require_visible(site_id, month)
    data = request.get_json(silent=True) or {}
    employee_id = data.get('employee_id')
    hub.add_note(
        business_id=g.business_id, site_id=site_id, month=month, user=g.current_user,
        body=data.get('body'), employee_id=_parse_uuid(employee_id, 'employee_id') if employee_id else None,
    )
    return api_response(status_code=201, data=hub.list_notes(
        business_id=g.business_id, site_id=site_id, month=month, current_user_id=g.current_user.id,
    ))


@payroll_hub_bp.route('/notes/<uuid:note_id>', methods=['DELETE'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def remove_note(note_id):
    hub.delete_note(business_id=g.business_id, note_id=note_id, user=g.current_user)
    return api_response(message='ההערה נמחקה')


# --- sending -------------------------------------------------------------------

@payroll_hub_bp.route('/sites/<uuid:site_id>/send', methods=['POST'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def send(site_id):
    month = _month_arg()
    data = request.get_json(silent=True) or {}
    business = BusinessRepository().get_by_id(g.business_id)
    channel = (data.get('channel') or '').upper()
    message = hub.send_reports(
        business_id=g.business_id,
        business_name=business.name if business else '',
        site_id=site_id,
        month=month,
        user=g.current_user,
        channel=channel,
        report_types=data.get('report_types') or [],
        body=data.get('body'),
        whatsapp_client=WhatsAppListenerClient.from_env() if channel == 'WHATSAPP' else None,
        email_sender=send_email_with_attachments if channel == 'EMAIL' else None,
    )
    return api_response(
        data=hub.list_messages(business_id=g.business_id, site_id=site_id, month=month),
        message='הדוחות נשלחו' if message.status == 'SENT' else 'השליחה נכשלה',
    )


@payroll_hub_bp.route('/sites/<uuid:site_id>/messages/sync', methods=['POST'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def sync_messages(site_id):
    """Pull the contractor's WhatsApp replies now."""
    month = _month_arg()
    site = hub._site_or_404(g.business_id, site_id)
    _require_visible(site.id, month)
    client = _reply_client()
    added = hub.sync_site_replies(business_id=g.business_id, site=site, client=client)
    return api_response(
        data={
            'messages': hub.list_messages(business_id=g.business_id, site_id=site.id, month=month),
            'added': added,
            'listener_configured': client is not None,
        },
        message=f'{added} תשובות חדשות' if added else 'אין תשובות חדשות',
    )


# --- files in the folders ------------------------------------------------------

def _file_site_arg(raw):
    """Site of a file request (None = the month's own folder), visibility checked."""
    if not raw:
        return None
    site_id = _parse_uuid(raw, 'site_id')
    return site_id


@payroll_hub_bp.route('/files', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def get_files():
    month = _month_arg()
    site_id = _file_site_arg(request.args.get('site_id'))
    if site_id:
        hub._site_or_404(g.business_id, site_id)
        _require_visible(site_id, month)
    return api_response(data=hub.list_files(
        business_id=g.business_id, month=month, site_id=site_id, current_user=g.current_user,
    ))


@payroll_hub_bp.route('/files', methods=['POST'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def upload_file():
    month = hub.parse_month(request.form.get('processing_month'))
    site_id = _file_site_arg(request.form.get('site_id'))
    if site_id:
        hub._site_or_404(g.business_id, site_id)
        _require_visible(site_id, month)
    upload = request.files.get('file')
    if upload is None:
        raise hub.HubError('לא נבחר קובץ')
    hub.add_file(
        business_id=g.business_id, month=month, site_id=site_id, user=g.current_user,
        file_name=upload.filename, content_type=upload.mimetype, data=upload.read(),
    )
    return api_response(status_code=201, data=hub.list_files(
        business_id=g.business_id, month=month, site_id=site_id, current_user=g.current_user,
    ), message='הקובץ נוסף לתיקייה')


@payroll_hub_bp.route('/files/<uuid:file_id>/download', methods=['GET'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def download_file(file_id):
    item = hub.get_file(business_id=g.business_id, file_id=file_id)
    if item.site_id:
        _require_visible(item.site_id, item.processing_month)
    return send_file(
        BytesIO(item.data), mimetype=item.content_type, as_attachment=True, download_name=item.file_name,
    )


@payroll_hub_bp.route('/files/<uuid:file_id>', methods=['DELETE'])
@token_required
@role_required(*HUB_ROLES)
@_guarded
def remove_file(file_id):
    item = hub.get_file(business_id=g.business_id, file_id=file_id)
    if item.site_id:
        _require_visible(item.site_id, item.processing_month)
    hub.delete_file(business_id=g.business_id, file_id=file_id, user=g.current_user)
    return api_response(message='הקובץ נמחק')
