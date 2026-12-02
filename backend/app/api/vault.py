"""The vault (הכספת) API: the organization's drive for payroll material.

Browse by site (site › months › reports, work cards, files) or by employee
(employee › months › work cards). Everything is live. The ``ACCOUNTANT`` role
can reach this blueprint and ``/api/auth`` only (see ``auth_utils.token_required``).
"""
import logging
from functools import wraps
from io import BytesIO

from flask import Blueprint, g, request, send_file

from ..auth_utils import role_required, token_required
from ..services import vault_service as vault
from .utils import api_response

logger = logging.getLogger(__name__)

vault_bp = Blueprint('vault', __name__, url_prefix='/api/vault')

VAULT_ROLES = ('ADMIN', 'ACCOUNTANT')


def _guarded(fn):
    """Feature flag, then VaultError -> response."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not vault.is_enabled():
            return api_response(status_code=404, message='The vault is not enabled', error='Not Found')
        try:
            return fn(*args, **kwargs)
        except vault.VaultError as exc:
            return api_response(status_code=exc.status_code, message=exc.message, error=exc.message)
    return wrapper


def _route(rule, methods=('GET',)):
    """A vault endpoint: authenticated, vault roles only, flag + errors handled."""
    def decorator(fn):
        return vault_bp.route(rule, methods=list(methods))(token_required(role_required(*VAULT_ROLES)(_guarded(fn))))
    return decorator


@vault_bp.route('/status', methods=['GET'])
@token_required
def status():
    enabled = vault.is_enabled()
    return api_response(data={'enabled': enabled, 'can_view': enabled and g.current_user.role in VAULT_ROLES})


@_route('/sites')
def sites():
    return api_response(data=vault.list_sites(g.business_id))


@_route('/employees')
def employees():
    found, total = vault.list_employees(g.business_id, request.args.get('q'))
    return api_response(data={'employees': found, 'total': total, 'limit': vault.EMPLOYEE_LIST_LIMIT})


@_route('/sites/<uuid:site_id>/months')
def site_months(site_id):
    return api_response(data=vault.site_months(g.business_id, site_id))


@_route('/sites/<uuid:site_id>/months/<month>')
def site_month(site_id, month):
    return api_response(data=vault.site_month(g.business_id, site_id, vault.parse_month(month), g.current_user))


@_route('/sites/<uuid:site_id>/months/<month>/reports/<report_type>')
def site_report(site_id, month, report_type):
    data, filename = vault.build_report(g.business_id, site_id, vault.parse_month(month), report_type)
    return send_file(BytesIO(data), mimetype=vault.XLSX_MIME, as_attachment=True, download_name=filename)


@_route('/sites/<uuid:site_id>/months/<month>/zip')
def site_month_zip(site_id, month):
    buffer, filename = vault.site_month_zip(g.business_id, site_id, vault.parse_month(month))
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name=filename)


@_route('/sites/<uuid:site_id>/months/<month>/files', methods=('POST',))
def upload_file(site_id, month):
    upload = request.files.get('file')
    if upload is None:
        raise vault.VaultError('לא נבחר קובץ')
    parsed = vault.parse_month(month)
    vault.add_file(
        g.business_id, site_id, parsed, g.current_user,
        file_name=upload.filename, content_type=upload.mimetype, data=upload.read(),
    )
    return api_response(
        status_code=201, message='הקובץ נוסף לתיקייה',
        data=vault.list_files(g.business_id, site_id, parsed, g.current_user),
    )


@_route('/employees/<uuid:employee_id>/months')
def employee_months(employee_id):
    return api_response(data=vault.employee_months(g.business_id, employee_id))


@_route('/employees/<uuid:employee_id>/months/<month>')
def employee_month(employee_id, month):
    return api_response(data=vault.employee_month(g.business_id, employee_id, vault.parse_month(month)))


@_route('/employees/<uuid:employee_id>/months/<month>/zip')
def employee_month_zip(employee_id, month):
    buffer, filename = vault.employee_month_zip(g.business_id, employee_id, vault.parse_month(month))
    return send_file(buffer, mimetype='application/zip', as_attachment=True, download_name=filename)


@_route('/cards/<uuid:card_id>/file')
def card_file(card_id):
    card, file = vault.card_file(g.business_id, card_id)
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
    item = vault.get_file(g.business_id, file_id)
    return send_file(BytesIO(item.data), mimetype=item.content_type, as_attachment=True, download_name=item.file_name)


@_route('/files/<uuid:file_id>', methods=('DELETE',))
def remove_file(file_id):
    vault.delete_file(g.business_id, file_id, g.current_user)
    return api_response(message='הקובץ נמחק')
