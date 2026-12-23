"""Check-ins API: the daily WhatsApp question about start and end of work.

Behind ``CHECKINS_ENABLED``. Settings are the admin's; the live hours view
(later) is also readable by operator managers, as the reports are.
"""
import logging
from datetime import date, datetime
from functools import wraps

from flask import Blueprint, g, request

from ..auth_utils import role_required, token_required
from ..extensions import db
from ..models.checkins import CheckinEmployeeState, CheckinPrompt
from ..models.sites import Employee
from ..services import checkins
from ..services.checkins import scheduler
from ..services.checkins import settings_service as cfg
from ..utils import utc_now
from .utils import api_response

logger = logging.getLogger(__name__)

checkins_bp = Blueprint('checkins', __name__, url_prefix='/api/checkins')

CONFIGURE_ROLES = ('ADMIN',)
VIEW_ROLES = ('ADMIN', 'OPERATOR_MANAGER')


def _guarded(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not checkins.is_enabled():
            return api_response(status_code=404, message='Check-ins are not enabled', error='Not Found')
        try:
            return fn(*args, **kwargs)
        except cfg.SettingsError as exc:
            db.session.rollback()
            return api_response(status_code=400, message=str(exc), error='Bad Request')
        except LookupError as exc:
            db.session.rollback()
            return api_response(status_code=404, message=str(exc), error='Not Found')
    return wrapper


def _admin(rule, methods=('GET',)):
    def decorator(fn):
        return checkins_bp.route(rule, methods=list(methods))(
            token_required(role_required(*CONFIGURE_ROLES)(_guarded(fn))))
    return decorator


@checkins_bp.route('/status', methods=['GET'])
@token_required
def status():
    """What the sidebar needs: is the feature on, and for any site of this account."""
    role = g.current_user.role
    enabled = checkins.is_enabled()
    has_sites = bool(enabled and g.business_id and cfg.enabled_site_ids(g.business_id))
    return api_response(data={
        'enabled': enabled,
        'can_configure': enabled and role in CONFIGURE_ROLES,
        'can_view': has_sites and role in VIEW_ROLES,
        'can_edit': has_sites and role in CONFIGURE_ROLES,
    })


def _decision_json(decision):
    return {
        'employee_id': str(decision.employee.id),
        'full_name': decision.employee.full_name,
        'site_id': str(decision.site_id),
        'ask_time': decision.ask_time.strftime('%H:%M'),
        'action': decision.action,
    }


def _settings_payload():
    settings = cfg.get_or_create_settings(g.business_id)
    rows = cfg.site_rows(g.business_id)
    today = scheduler.local_now().date()
    decisions = scheduler.decide_day(settings, today, check_calendar=False)
    per_site = {}
    for decision in decisions:
        bucket = per_site.setdefault(decision.site_id, {'employees': 0, 'reachable': 0})
        bucket['employees'] += 1
        bucket['reachable'] += decision.action == scheduler.ASK
    sites = []
    for site in cfg.candidate_sites(g.business_id):
        item = cfg.site_json(site, settings, rows.get(site.id))
        item.update(per_site.get(site.id, {'employees': 0, 'reachable': 0}))
        sites.append(item)
    db.session.commit()  # keeps a first-time settings row
    return {
        'settings': cfg.settings_json(settings),
        'sites': sites,
        'usage': {
            'month': today.strftime('%Y-%m'),
            'messages': scheduler.messages_used(g.business_id, today),
            'cap': settings.monthly_message_cap,
        },
        'not_reachable': [_decision_json(d) for d in decisions if d.action != scheduler.ASK],
    }


@_admin('/settings')
def get_settings():
    return api_response(data=_settings_payload())


@_admin('/settings', methods=('PUT',))
def put_settings():
    cfg.update_settings(g.business_id, request.get_json(silent=True) or {}, g.current_user.id)
    db.session.commit()
    return api_response(data=_settings_payload())


@_admin('/sites/<uuid:site_id>', methods=('PUT',))
def put_site(site_id):
    cfg.update_site(g.business_id, site_id, request.get_json(silent=True) or {})
    db.session.commit()
    return api_response(data=_settings_payload())


@_admin('/preview')
def preview():
    """Who would be asked on a day (today by default), without writing or sending
    anything, and what was already planned for it."""
    raw = request.args.get('date')
    try:
        day = datetime.strptime(raw, '%Y-%m-%d').date() if raw else scheduler.local_now().date()
    except ValueError:
        return api_response(status_code=400, message='Invalid date (YYYY-MM-DD)', error='Bad Request')
    settings = cfg.get_or_create_settings(g.business_id)
    working_day = scheduler.is_working_day(settings, day)
    decisions = scheduler.decide_day(settings, day)
    prompts = {
        prompt.employee_id: prompt for prompt in CheckinPrompt.query.filter_by(
            business_id=g.business_id, work_date=day)
    }
    rows = []
    for decision in decisions:
        item = _decision_json(decision)
        prompt = prompts.get(decision.employee.id)
        item['prompt'] = None if prompt is None else {
            'status': prompt.status, 'dry_run': prompt.dry_run, 'skip_reason': prompt.skip_reason,
            'last_error': prompt.last_error,
        }
        rows.append(item)
    db.session.commit()
    return api_response(data={
        'date': day.isoformat(),
        'mode': settings.mode,
        'dry_run': settings.dry_run,
        'working_day': working_day,
        'to_ask': sum(1 for d in decisions if d.action == scheduler.ASK),
        'employees': rows,
    })


def _set_paused(employee_id, paused):
    employee = Employee.query.filter_by(id=employee_id, business_id=g.business_id).first()
    if employee is None:
        raise LookupError('Employee not found')
    state = CheckinEmployeeState.query.filter_by(employee_id=employee.id).first()
    if state is None:
        state = CheckinEmployeeState(business_id=g.business_id, employee_id=employee.id)
        db.session.add(state)
    state.paused_at = utc_now() if paused else None
    state.paused_reason = 'ADMIN' if paused else None
    state.unanswered_streak = 0
    db.session.commit()
    return api_response(data=_settings_payload())


@_admin('/employees/<uuid:employee_id>/pause', methods=('POST',))
def pause_employee(employee_id):
    return _set_paused(employee_id, True)


@_admin('/employees/<uuid:employee_id>/resume', methods=('POST',))
def resume_employee(employee_id):
    return _set_paused(employee_id, False)
