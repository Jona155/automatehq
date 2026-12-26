"""An employee's hours per site for one month, for employees who worked at several.

Read off the same card the reports use for that employee (approved first, then
the newest, across all their cards of the month: ``load_hours_matrix_for_sites``),
with each day counted at the site it is attributed to, else the card's site.
So the hours per site here are the employee's totals in each site's Summary
report, and their sum is the Salary report's row.

Only days with hours count (a status day such as sick or vacation holds none).
A card's single monthly figure (``monthly_total_hours``) never applies here: it
is used only for an employee whose days all belong to one site.
"""
from collections import defaultdict
from datetime import date

from sqlalchemy import case, func

from ...extensions import db
from ...models.sites import Site
from ...models.work_cards import WorkCard, WorkCardDayEntry


def _report_cards(business_id, month, employee_ids, approved_only):
    ranked = db.session.query(
        WorkCard.id.label('work_card_id'),
        WorkCard.site_id,
        WorkCard.employee_id,
        func.row_number().over(
            partition_by=WorkCard.employee_id,
            order_by=[case((WorkCard.review_status == 'APPROVED', 1), else_=2), WorkCard.created_at.desc()],
        ).label('rank'),
    ).filter(
        WorkCard.business_id == business_id,
        WorkCard.processing_month == month,
        WorkCard.employee_id.isnot(None),
    )
    if employee_ids is not None:
        ranked = ranked.filter(WorkCard.employee_id.in_(list(employee_ids)))
    if approved_only:
        ranked = ranked.filter(WorkCard.review_status == 'APPROVED')
    ranked = ranked.subquery()
    return db.session.query(ranked.c.work_card_id, ranked.c.site_id, ranked.c.employee_id).filter(
        ranked.c.rank == 1
    ).all()


def load_multi_site_hours(business_id, month: date, employee_ids=None, approved_only=False):
    """``{employee_id_str: {'total': h, 'sites': [{'site_id', 'site_name', 'hours'}]}}``
    for the employees (all of the business's when ``employee_ids`` is None) whose
    hours this month fall at more than one site. Sites are listed by hours, most first.
    ``approved_only`` matches a report loaded with that option (only approved cards count).
    """
    month = month.replace(day=1)
    if employee_ids is not None:
        employee_ids = list({eid for eid in employee_ids if eid})
        if not employee_ids:
            return {}
    cards = _report_cards(business_id, month, employee_ids, approved_only)
    if not cards:
        return {}
    card_meta = {row.work_card_id: (row.site_id, row.employee_id) for row in cards}

    entries = db.session.query(
        WorkCardDayEntry.work_card_id,
        WorkCardDayEntry.total_hours,
        WorkCardDayEntry.attributed_site_id,
    ).filter(
        WorkCardDayEntry.work_card_id.in_(list(card_meta)),
        WorkCardDayEntry.day_status.is_(None),
        WorkCardDayEntry.total_hours > 0,
    ).all()

    hours = defaultdict(lambda: defaultdict(float))  # employee -> site -> hours
    for entry in entries:
        card_site_id, employee_id = card_meta[entry.work_card_id]
        hours[employee_id][entry.attributed_site_id or card_site_id] += float(entry.total_hours)

    multi = {employee_id: per_site for employee_id, per_site in hours.items() if len(per_site) > 1}
    if not multi:
        return {}
    site_ids = {site_id for per_site in multi.values() for site_id in per_site if site_id}
    names = {
        site.id: site.site_name
        for site in Site.query.filter(Site.business_id == business_id, Site.id.in_(list(site_ids))).all()
    } if site_ids else {}

    result = {}
    for employee_id, per_site in multi.items():
        sites = sorted(
            (
                {'site_id': str(site_id) if site_id else None, 'site_name': names.get(site_id), 'hours': round(h, 2)}
                for site_id, h in per_site.items()
            ),
            key=lambda s: (-s['hours'], s['site_name'] or ''),
        )
        result[str(employee_id)] = {'total': round(sum(per_site.values()), 2), 'sites': sites}
    return result
