"""Apartments API. ADMIN reads and writes, OPERATOR_MANAGER reads only; behind
``APARTMENTS_ENABLED``. The rules live in ``services/apartments_service.py``."""
import uuid
from functools import wraps
from io import BytesIO

from flask import Blueprint, g, request, send_file

from ..auth_utils import role_required, token_required
from ..extensions import db
from ..services import apartments_service as apartments
from ..services.apartment_intake import feed, items
from .utils import api_response

apartments_bp = Blueprint('apartments', __name__, url_prefix='/api/apartments')

VIEW_ROLES = ('ADMIN', 'OPERATOR_MANAGER')
EDIT_ROLES = ('ADMIN',)


def _guarded(fn):
    """Feature flag, then ApartmentError -> response."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not apartments.is_enabled():
            return api_response(status_code=404, message='Apartments are not enabled', error='Not Found')
        try:
            return fn(*args, **kwargs)
        except apartments.ApartmentError as exc:
            db.session.rollback()
            return api_response(status_code=exc.status_code, message=exc.message, error=exc.message, data=exc.data)
    return wrapper


def _route(rule, method='GET', roles=EDIT_ROLES):
    def decorator(fn):
        return apartments_bp.route(rule, methods=[method])(token_required(role_required(*roles)(_guarded(fn))))
    return decorator


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise apartments.ApartmentError('לא התקבלו נתונים')
    return data


@apartments_bp.route('/status', methods=['GET'])
@token_required
def status():
    enabled, role = apartments.is_enabled(), g.current_user.role
    return api_response(data={
        'enabled': enabled,
        'can_view': enabled and role in VIEW_ROLES,
        'can_edit': enabled and role in EDIT_ROLES,
    })


@_route('', roles=VIEW_ROLES)
def list_apartments():
    return api_response(data=apartments.list_apartments(g.business_id))


# ----- messages from the WhatsApp groups -----

@_route('/items', roles=VIEW_ROLES)
def list_items():
    data = items.list_items(
        g.business_id, request.args.get('view', 'all'),
        request.args.get('apartment_id', type=uuid.UUID), request.args.get('before'))
    return api_response(data={**data, 'counts': items.counts(g.business_id)})


@_route('/items/<uuid:item_id>', 'PUT')
def update_item(item_id):
    return api_response(data=items.update_item(g.business_id, item_id, g.current_user.id, _body()))


@_route('/items/<uuid:item_id>/file', roles=VIEW_ROLES)
def item_file(item_id):
    file = items.get_file(g.business_id, item_id)
    response = send_file(BytesIO(file.data), mimetype=file.content_type, as_attachment=True,
                         download_name=file.file_name)
    response.headers['Cache-Control'] = 'private, max-age=86400'
    return response


@_route('/groups')
def list_groups():
    return api_response(data=feed.linked_groups(g.business_id))


@_route('/groups/available')
def available_groups():
    return api_response(data=feed.available_groups(g.business_id))


@_route('/groups', 'POST')
def link_group():
    return api_response(data=feed.link_group(g.business_id, _body().get('chat_id')), status_code=201)


@_route('/groups/<uuid:group_id>', 'DELETE')
def unlink_group(group_id):
    return api_response(data=feed.unlink_group(g.business_id, group_id))


@_route('/<uuid:apartment_id>', roles=VIEW_ROLES)
def get_apartment(apartment_id):
    return api_response(data=apartments.get_apartment(g.business_id, apartment_id))


@_route('', 'POST')
def create_apartment():
    return api_response(data=apartments.create_apartment(g.business_id, _body()), status_code=201)


@_route('/<uuid:apartment_id>', 'PUT')
def update_apartment(apartment_id):
    return api_response(data=apartments.update_apartment(g.business_id, apartment_id, _body()))


@_route('/<uuid:apartment_id>/residents', 'POST')
def add_residents(apartment_id):
    return api_response(data=apartments.add_residents(g.business_id, apartment_id, _body()))


@_route('/<uuid:apartment_id>/residents/<uuid:resident_id>/move-out', 'POST')
def move_out(apartment_id, resident_id):
    return api_response(data=apartments.move_out(g.business_id, apartment_id, resident_id, _body()))


@_route('/<uuid:apartment_id>/residents/<uuid:resident_id>', 'DELETE')
def delete_stay(apartment_id, resident_id):
    return api_response(data=apartments.delete_stay(g.business_id, apartment_id, resident_id))
