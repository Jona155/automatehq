"""Check-ins API: the daily WhatsApp question about start and end of work.

Behind ``CHECKINS_ENABLED``. Settings are the admin's; the live hours view
(later) is also readable by operator managers, as the reports are.
"""
import logging
import uuid
from datetime import date, datetime
from functools import wraps

from flask import Blueprint, g, request

from ..auth_utils import role_required, token_required
from ..extensions import db
from sqlalchemy import case, func

from ..models.checkins import (
    PROMPT_ANSWERED, PROMPT_NO_REPLY, PROMPT_SENT, REPORT_NEEDS_REVIEW,
    CheckinDayReport, CheckinEmployeeState, CheckinMessage, CheckinPrompt,
)
from ..models.business import Business
from ..models.sites import Employee
from ..services import checkins
from ..services.checkins import live_view, scheduler, texts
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
        except live_view.LiveViewError as exc:
            db.session.rollback()
            return api_response(status_code=400, message=str(exc), error='Bad Request')
        except live_view.NotEnabled:
            db.session.rollback()
            return api_response(status_code=403, message='Check-ins are not enabled for this site', error='Forbidden')
        except LookupError as exc:
            db.session.rollback()
            return api_response(status_code=404, message=str(exc), error='Not Found')
    return wrapper


def _admin(rule, methods=('GET',)):
    def decorator(fn):
        return checkins_bp.route(rule, methods=list(methods))(
            token_required(role_required(*CONFIGURE_ROLES)(_guarded(fn))))
    return decorator


def _viewer(rule, methods=('GET',), roles=VIEW_ROLES):
    def decorator(fn):
        return checkins_bp.route(rule, methods=list(methods))(
            token_required(role_required(*roles)(_guarded(fn))))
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


_ASKED = (PROMPT_SENT, PROMPT_ANSWERED, PROMPT_NO_REPLY)


def _last_asked_day(today):
    """The latest day before today on which questions really went out, and per
    site how many employees were asked and how many answered (a day with two
    questions counts each employee once). ``(None, {})`` when none."""
    asked = [CheckinPrompt.business_id == g.business_id, CheckinPrompt.dry_run.is_(False),
             CheckinPrompt.status.in_(_ASKED)]
    day = db.session.query(func.max(CheckinPrompt.work_date)).filter(
        *asked, CheckinPrompt.work_date < today).scalar()
    if day is None:
        return None, {}
    counts = db.session.query(
        CheckinPrompt.site_id, func.count(func.distinct(CheckinPrompt.employee_id)),
        func.count(func.distinct(case((CheckinPrompt.status == PROMPT_ANSWERED, CheckinPrompt.employee_id)))),
    ).filter(*asked, CheckinPrompt.work_date == day).group_by(CheckinPrompt.site_id).all()
    return day, {site_id: {'asked': int(n), 'answered': int(answered or 0)} for site_id, n, answered in counts}


def _settings_payload():
    settings = cfg.get_or_create_settings(g.business_id)
    rows = cfg.site_rows(g.business_id)
    today = scheduler.local_now().date()
    last_day, last_by_site = _last_asked_day(today)
    needs_review = CheckinDayReport.query.filter_by(
        business_id=g.business_id, state=REPORT_NEEDS_REVIEW, processing_month=today.replace(day=1)).count()
    working_day = scheduler.is_working_day(settings, today)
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
        item['last_day'] = last_by_site.get(site.id)
        sites.append(item)
    db.session.commit()  # keeps a first-time settings row
    return {
        'settings': cfg.settings_json(settings),
        'sites': sites,
        'usage': {
            'month': today.strftime('%Y-%m'),
            'messages': scheduler.messages_used(g.business_id, today),
            'cap': settings.monthly_message_cap,
            # The most one employee can be sent in a day under the saved settings.
            'per_employee_per_day': cfg.messages_per_day(settings),
        },
        # The exact messages employees will receive, in the chosen language.
        'message_preview': texts.preview(settings, _business_name(), today),
        'not_reachable': [_decision_json(d) for d in decisions if d.action != scheduler.ASK],
        # What the page shows up front.
        'today': {
            'date': today.isoformat(),
            'working_day': working_day,
            'employees': len(decisions),
            'to_ask': sum(d.action == scheduler.ASK for d in decisions) if working_day else 0,
        },
        'last_day': None if last_day is None else {
            'date': last_day.isoformat(),
            'asked': sum(c['asked'] for c in last_by_site.values()),
            'answered': sum(c['answered'] for c in last_by_site.values()),
        },
        'needs_review': needs_review,
    }


def _business_name():
    business = db.session.get(Business, g.business_id)
    return business.name if business else ''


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


HIDDEN_OUTCOMES = ('NOT_ABOUT_HOURS', 'NOTED', 'REACTION')


@_admin('/replies')
def replies():
    """The latest replies, what each was read as and what was recorded: the
    admin's window on how the reading is going."""
    try:
        limit = max(1, min(int(request.args.get('limit', 50)), 200))
    except ValueError:
        limit = 50
    messages = CheckinMessage.query.filter(
        CheckinMessage.business_id == g.business_id,
        # Only what bears on the hours: other messages are not kept or shown.
        CheckinMessage.outcome.notin_(HIDDEN_OUTCOMES) | CheckinMessage.outcome.is_(None),
    ).order_by(
        CheckinMessage.received_at.desc(), CheckinMessage.created_at.desc()).limit(limit).all()
    names = dict(Employee.query.with_entities(Employee.id, Employee.full_name).filter(
        Employee.id.in_({m.employee_id for m in messages if m.employee_id})))
    prompts = {p.id: p for p in CheckinPrompt.query.filter(
        CheckinPrompt.id.in_({m.prompt_id for m in messages if m.prompt_id}))}
    reports = {r.source_message_id: r for r in CheckinDayReport.query.filter(
        CheckinDayReport.source_message_id.in_([m.id for m in messages]))}
    rows = []
    for message in messages:
        prompt = prompts.get(message.prompt_id)
        report = reports.get(message.id)
        reading = message.model_reading or {}
        rows.append({
            'id': str(message.id),
            'employee_id': str(message.employee_id) if message.employee_id else None,
            'full_name': names.get(message.employee_id),
            'work_date': prompt.work_date.isoformat() if prompt else None,
            'received_at': message.received_at.isoformat() if message.received_at else None,
            'event_type': message.event_type,
            'media_type': message.media_type,
            'text': message.text,
            'outcome': message.outcome,
            'why': reading.get('why') or reading.get('reason'),
            'recorded': None if report is None else {
                'state': report.state,
                'from_time': report.from_time.strftime('%H:%M') if report.from_time else None,
                'to_time': report.to_time.strftime('%H:%M') if report.to_time else None,
                'total_hours': float(report.total_hours) if report.total_hours is not None else None,
                'day_status': report.day_status,
            },
        })
    return api_response(data={'replies': rows})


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


# --- live hours -----------------------------------------------------------------
@_viewer('/live/sites')
def live_sites():
    """The sites the Live hours page may show: only those with check-ins on."""
    return api_response(data={'sites': [
        {'id': str(site.id), 'name': site.site_name} for site in live_view.enabled_sites(g.business_id)
    ]})


@_viewer('/live')
def live_month():
    try:
        site_id = uuid.UUID(request.args.get('site_id', ''))
        month = datetime.strptime(request.args.get('month', ''), '%Y-%m').date()
    except ValueError:
        return api_response(status_code=400, message='site_id and month (YYYY-MM) are required', error='Bad Request')
    site = live_view.require_site(g.business_id, site_id)
    payload = live_view.build(g.business_id, site, month, scheduler.local_now().date())
    payload['can_edit'] = g.current_user.role in CONFIGURE_ROLES
    return api_response(data=payload)


@_viewer('/live/day', methods=('PUT',), roles=CONFIGURE_ROLES)
def live_set_day():
    """Set, correct or clear one employee-day by hand."""
    body = request.get_json(silent=True) or {}
    try:
        site_id = uuid.UUID(str(body.get('site_id', '')))
        employee_id = uuid.UUID(str(body.get('employee_id', '')))
        day = datetime.strptime(str(body.get('date', '')), '%Y-%m-%d').date()
    except ValueError:
        return api_response(status_code=400, message='site_id, employee_id and date are required', error='Bad Request')
    site = live_view.require_site(g.business_id, site_id)
    today = scheduler.local_now().date()
    live_view.set_day(g.business_id, site, employee_id, day, body, g.current_user.id, today)
    db.session.commit()
    payload = live_view.build(g.business_id, site, day, today)
    payload['can_edit'] = True
    return api_response(data=payload)
