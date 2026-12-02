import os
import logging
from datetime import date, datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple, Optional

from flask import Blueprint, g, request
from sqlalchemy import func, and_, or_, case

from ..auth_utils import token_required
from ..extensions import db
from ..models.sites import Site, Employee
from ..models.work_cards import WorkCard, WorkCardExtraction
from ..models.audit import ExportRun
from .utils import api_response

logger = logging.getLogger(__name__)

dashboard_bp = Blueprint('dashboard', __name__, url_prefix='/api/dashboard')

CACHE_TTL_SECONDS = int(os.environ.get('DASHBOARD_CACHE_TTL_SECONDS', 300))
_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _add_months(d: date, months: int) -> date:
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    return date(year, month, 1)


def _parse_month_param(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return _month_start(datetime.now(timezone.utc).date())
    try:
        if len(raw) == 7:
            parsed = datetime.strptime(raw, "%Y-%m").date()
        else:
            parsed = datetime.strptime(raw, "%Y-%m-%d").date()
        return _month_start(parsed)
    except ValueError:
        return None


def _get_cached(key: Tuple[str, str]) -> Optional[Dict[str, Any]]:
    cached = _CACHE.get(key)
    if not cached:
        return None
    age = (datetime.now(timezone.utc) - cached["ts"]).total_seconds()
    if age > CACHE_TTL_SECONDS:
        _CACHE.pop(key, None)
        return None
    return cached["data"]


def _set_cached(key: Tuple[str, str], data: Dict[str, Any]) -> None:
    _CACHE[key] = {"ts": datetime.now(timezone.utc), "data": data}


def _has_open_card_work(row) -> bool:
    """Whether cards filed under a site still need something done this month."""
    return any(int(value or 0) > 0 for value in (
        row.needs_review, row.needs_assignment, row.rejected,
        row.extractions_processing, row.extractions_failed,
    ))


def invalidate_business_cache(business_id) -> None:
    """Drop all cached dashboard payloads for a business — call on writes that affect aggregates."""
    bid = str(business_id)
    for key in [k for k in _CACHE.keys() if k[0] == bid]:
        _CACHE.pop(key, None)


@dashboard_bp.route('/summary', methods=['GET'])
@token_required
def get_dashboard_summary():
    """
    Returns a single payload for dashboard metrics/charts to minimize DB round-trips.
    Optional query param: month=YYYY-MM or YYYY-MM-DD (defaults to current month).
    """
    try:
        month_param = request.args.get('month')
        month_start = _parse_month_param(month_param)
        if not month_start:
            return api_response(
                status_code=400,
                message="Invalid month format. Use YYYY-MM or YYYY-MM-DD",
                error="Bad Request"
            )

        business_id = str(g.business_id)
        cache_key = (business_id, month_start.isoformat())

        # Always compute fresh — the worker updates this asynchronously so it must
        # bypass the cache to stay accurate.
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start + timedelta(days=1)
        today_unassigned_count = int(db.session.query(func.count(WorkCard.id)).filter(
            WorkCard.business_id == g.business_id,
            WorkCard.employee_id.is_(None),
            WorkCard.review_status == 'NEEDS_ASSIGNMENT',
            WorkCard.created_at >= today_start,
            WorkCard.created_at < today_end,
        ).scalar() or 0)

        bust_cache = request.args.get('bust_cache') == '1'
        if not bust_cache:
            cached = _get_cached(cache_key)
            if cached:
                return api_response(
                    data={**cached, "today_unassigned_count": today_unassigned_count},
                    meta={"cached": True, "cache_ttl_seconds": CACHE_TTL_SECONDS},
                )

        # Core counts
        sites_count = db.session.query(func.count(Site.id)).filter(
            Site.business_id == g.business_id,
            Site.is_active.is_(True)
        ).scalar() or 0

        employees_count = db.session.query(func.count(Employee.id)).filter(
            Employee.business_id == g.business_id,
            Employee.is_active.is_(True)
        ).scalar() or 0

        work_cards_count = db.session.query(func.count(WorkCard.id)).outerjoin(
            Site, Site.id == WorkCard.site_id
        ).filter(
            WorkCard.business_id == g.business_id,
            WorkCard.processing_month == month_start,
            or_(WorkCard.site_id.is_(None), Site.is_active.is_(True))
        ).scalar() or 0

        # Top 5 active sites by active employee counts
        sites_rows = db.session.query(
            Site.id,
            Site.site_name,
            func.count(Employee.id).label("employee_count")
        ).outerjoin(
            Employee,
            and_(
                Employee.site_id == Site.id,
                Employee.business_id == g.business_id,
                Employee.is_active.is_(True)
            )
        ).filter(
            Site.business_id == g.business_id,
            Site.is_active.is_(True)
        ).group_by(
            Site.id, Site.site_name
        ).order_by(
            func.count(Employee.id).desc(),
            Site.site_name.asc()
        ).limit(5).all()

        sites_table = [
            {
                "site_id": str(row.id),
                "site_name": row.site_name,
                "employee_count": int(row.employee_count or 0),
            }
            for row in sites_rows
        ]

        # Work card status distribution (current month)
        status_rows = db.session.query(
            WorkCard.review_status,
            func.count(WorkCard.id).label("count")
        ).outerjoin(
            Site, Site.id == WorkCard.site_id
        ).filter(
            WorkCard.business_id == g.business_id,
            WorkCard.processing_month == month_start,
            or_(WorkCard.site_id.is_(None), Site.is_active.is_(True))
        ).group_by(WorkCard.review_status).all()

        work_card_status = [
            {"status": row.review_status, "count": int(row.count or 0)}
            for row in status_rows
        ]

        # Trends for last 12 months (inclusive)
        end_month = month_start
        start_month = _add_months(end_month, -11)
        end_month_exclusive = _add_months(end_month, 1)

        months: List[date] = []
        current = start_month
        while current <= end_month:
            months.append(current)
            current = _add_months(current, 1)

        month_labels = [m.strftime("%Y-%m") for m in months]

        employee_trend_rows = db.session.query(
            func.date_trunc('month', Employee.created_at).label("month"),
            func.count(Employee.id).label("count")
        ).filter(
            Employee.business_id == g.business_id,
            Employee.is_active.is_(True),
            Employee.created_at >= start_month,
            Employee.created_at < end_month_exclusive
        ).group_by("month").all()

        site_trend_rows = db.session.query(
            func.date_trunc('month', Site.created_at).label("month"),
            func.count(Site.id).label("count")
        ).filter(
            Site.business_id == g.business_id,
            Site.created_at >= start_month,
            Site.created_at < end_month_exclusive
        ).group_by("month").all()

        work_card_trend_rows = db.session.query(
            WorkCard.processing_month.label("month"),
            func.count(WorkCard.id).label("count")
        ).filter(
            WorkCard.business_id == g.business_id,
            WorkCard.processing_month >= start_month,
            WorkCard.processing_month <= end_month
        ).group_by("month").all()

        def _trend_map(rows):
            mapped = {}
            for row in rows:
                month_val = row.month.date() if hasattr(row.month, "date") else row.month
                mapped[_month_start(month_val)] = int(row.count or 0)
            return mapped

        employee_map = _trend_map(employee_trend_rows)
        site_map = _trend_map(site_trend_rows)
        work_card_map = _trend_map(work_card_trend_rows)

        trends = {
            "months": month_labels,
            "employees": [employee_map.get(m, 0) for m in months],
            "sites": [site_map.get(m, 0) for m in months],
            "work_cards": [work_card_map.get(m, 0) for m in months],
        }

        # Sites review table — per-site status breakdown for the selected month.
        #
        # People counts (employees / with card / approved / missing): for the
        # month, each active employee counts at exactly one site — the site of
        # the card the site reports read for them (approved first, then newest;
        # see load_hours_matrix_for_sites), or their home site while they have
        # no card. An employee moved to another site after their card was filed
        # therefore stays with the card's site, and a site whose cards belong to
        # employees homed elsewhere still shows up.
        ranked_cards = (
            db.session.query(
                WorkCard.employee_id.label("employee_id"),
                WorkCard.site_id.label("site_id"),
                WorkCard.review_status.label("review_status"),
                func.row_number().over(
                    partition_by=WorkCard.employee_id,
                    order_by=[
                        case((WorkCard.review_status == 'APPROVED', 1), else_=2),
                        WorkCard.created_at.desc(),
                    ],
                ).label("rank"),
            )
            .filter(
                WorkCard.business_id == g.business_id,
                WorkCard.processing_month == month_start,
                WorkCard.employee_id.isnot(None),
            )
            .subquery()
        )
        counted_site = func.coalesce(ranked_cards.c.site_id, Employee.site_id)
        emp_sub = (
            db.session.query(
                counted_site.label("site_id"),
                func.count(Employee.id).label("active_employee_count"),
                func.count(ranked_cards.c.employee_id).label("employees_with_cards"),
                func.count(case(
                    (ranked_cards.c.review_status == 'APPROVED', Employee.id),
                )).label("approved"),
            )
            .outerjoin(
                ranked_cards,
                and_(ranked_cards.c.employee_id == Employee.id, ranked_cards.c.rank == 1),
            )
            .filter(Employee.business_id == g.business_id, Employee.is_active.is_(True))
            .group_by(counted_site)
            .subquery()
        )

        # Review workload: the cards filed under each site, counted per unique
        # employee so multiple uploads for one employee don't inflate totals.
        # Also includes extraction status counts via LEFT JOIN to avoid a separate subquery.
        wc_sub = (
            db.session.query(
                WorkCard.site_id.label("site_id"),
                func.count(func.distinct(case(
                    (WorkCard.review_status == 'NEEDS_REVIEW', WorkCard.employee_id),
                ))).label("needs_review"),
                func.count(case(
                    (WorkCard.employee_id.is_(None), WorkCard.id),
                )).label("needs_assignment"),
                func.count(func.distinct(case(
                    (WorkCard.review_status == 'REJECTED', WorkCard.employee_id),
                ))).label("rejected"),
                func.count(case(
                    (WorkCardExtraction.status.in_(['PENDING', 'RUNNING']), WorkCardExtraction.id),
                )).label("extractions_processing"),
                func.count(case(
                    (WorkCardExtraction.status == 'FAILED', WorkCardExtraction.id),
                )).label("extractions_failed"),
            )
            .outerjoin(WorkCardExtraction, WorkCardExtraction.work_card_id == WorkCard.id)
            .filter(WorkCard.business_id == g.business_id, WorkCard.processing_month == month_start)
            .group_by(WorkCard.site_id)
            .subquery()
        )

        # Export readiness per site
        export_sub = (
            db.session.query(
                ExportRun.site_id.label("site_id"),
                func.count(ExportRun.id).label("export_count"),
                func.max(ExportRun.created_at).label("last_exported_at"),
            )
            .filter(ExportRun.business_id == g.business_id, ExportRun.processing_month == month_start)
            .group_by(ExportRun.site_id)
            .subquery()
        )

        review_rows = (
            db.session.query(
                Site.id.label("site_id"),
                Site.site_name.label("site_name"),
                func.coalesce(emp_sub.c.active_employee_count, 0).label("active_employee_count"),
                func.coalesce(emp_sub.c.employees_with_cards, 0).label("employees_with_cards"),
                func.coalesce(emp_sub.c.approved, 0).label("approved"),
                func.coalesce(wc_sub.c.needs_review, 0).label("needs_review"),
                func.coalesce(wc_sub.c.needs_assignment, 0).label("needs_assignment"),
                func.coalesce(wc_sub.c.rejected, 0).label("rejected"),
                func.coalesce(wc_sub.c.extractions_processing, 0).label("extractions_processing"),
                func.coalesce(wc_sub.c.extractions_failed, 0).label("extractions_failed"),
                func.coalesce(export_sub.c.export_count, 0).label("export_count"),
                export_sub.c.last_exported_at.label("last_exported_at"),
            )
            # LEFT JOINs so an active site appears with ZERO uploaded cards
            # (missing = its whole headcount) or with cards but no employees.
            .outerjoin(wc_sub, wc_sub.c.site_id == Site.id)
            .outerjoin(emp_sub, emp_sub.c.site_id == Site.id)
            .outerjoin(export_sub, export_sub.c.site_id == Site.id)
            .filter(Site.business_id == g.business_id, Site.is_active.is_(True))
            .all()
        )

        sites_review_table = sorted(
            [{"site_id": str(row.site_id), "site_name": row.site_name,
              "active_employee_count": int(row.active_employee_count),
              "employees_with_cards": int(row.employees_with_cards),
              "missing_work_cards": max(int(row.active_employee_count) - int(row.employees_with_cards), 0),
              "approved": int(row.approved), "needs_review": int(row.needs_review),
              "needs_assignment": int(row.needs_assignment), "rejected": int(row.rejected),
              "extractions_processing": int(row.extractions_processing),
              "extractions_failed": int(row.extractions_failed),
              "export_count": int(row.export_count),
              "last_exported_at": row.last_exported_at.isoformat() if row.last_exported_at else None}
             for row in review_rows
             # A site with no employees this month still shows while cards
             # filed under it need work (e.g. waiting for assignment).
             if int(row.active_employee_count) > 0 or _has_open_card_work(row)],
            key=lambda x: x["needs_review"] + x["needs_assignment"],
            reverse=True,
        )

        payload = {
            "month": month_start.isoformat(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "metrics": {
                "sites": int(sites_count),
                "employees": int(employees_count),
                "work_cards": int(work_cards_count),
            },
            "sites_table": sites_table,
            "work_card_status": work_card_status,
            "trends": trends,
            "sites_review_table": sites_review_table,
        }

        _set_cached(cache_key, payload)
        return api_response(
            data={**payload, "today_unassigned_count": today_unassigned_count},
            meta={"cached": False, "cache_ttl_seconds": CACHE_TTL_SECONDS},
        )
    except Exception as e:
        logger.exception("Failed to load dashboard summary")
        return api_response(status_code=500, message="Failed to load dashboard summary", error=str(e))
