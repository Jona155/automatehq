"""Which apartment a message is about.

Works from what is written plus the facts the system already has. Each match
says whether it is ``sure``: sure ones are filed at once, the others are only
a suggestion for the person who reviews. Two apartments that fit equally well
are no match at all.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
from uuid import UUID

from ...extensions import db
from ...models.apartments import Apartment, ApartmentResident, ApartmentSite, EXPENSE
from ...models.sites import Employee, Site
from ...utils import normalize_phone

TEXT, QUOTE, ALBUM, MODEL, SITE, SENDER, CONTEXT, MANUAL = (
    'TEXT', 'QUOTE', 'ALBUM', 'MODEL', 'SITE', 'SENDER', 'CONTEXT', 'MANUAL')
MIN_MODEL_CONFIDENCE = 0.8


@dataclass
class Match:
    apartment_id: Optional[UUID] = None
    by: Optional[str] = None
    sure: bool = False
    several: bool = False  # more than one apartment is named


@dataclass
class Directory:
    """The business's open apartments and everything that points at them."""
    apartments: List[Apartment] = field(default_factory=list)
    names: Dict[str, Set[UUID]] = field(default_factory=lambda: defaultdict(set))
    sites: Dict[str, Set[UUID]] = field(default_factory=lambda: defaultdict(set))
    phones: Dict[str, Set[UUID]] = field(default_factory=lambda: defaultdict(set))
    site_names: Dict[UUID, List[str]] = field(default_factory=lambda: defaultdict(list))


def clean(text: Optional[str]) -> str:
    """Lower case, no punctuation or geresh, single spaces."""
    text = re.sub(r"[\"'׳״`´’]", '', (text or '').lower())
    return ' '.join(re.sub(r'[^\w]+', ' ', text).split())


def _usable(name: str) -> bool:
    # "7" alone would match any number in a message.
    return len(name) >= 3 and re.search(r'[^\W\d]', name) is not None


def load_directory(business_id) -> Directory:
    directory = Directory(apartments=Apartment.query.filter(
        Apartment.business_id == business_id, Apartment.status != 'CLOSED').order_by(Apartment.name).all())
    ids = [a.id for a in directory.apartments]
    for apartment in directory.apartments:
        name = clean(apartment.name)
        street = clean((apartment.address or '').split(',')[0])
        aliases = {name if _usable(name) else f'דירה {name}', clean(apartment.address)}
        if re.search(r'\d', street):
            aliases.add(street)
        for alias in filter(_usable, aliases):
            directory.names[alias].add(apartment.id)
        if normalize_phone(apartment.landlord_phone):
            directory.phones[normalize_phone(apartment.landlord_phone)].add(apartment.id)
    if not ids:
        return directory
    for apartment_id, site_name in (
        db.session.query(ApartmentSite.apartment_id, Site.site_name)
        .join(Site, Site.id == ApartmentSite.site_id).filter(ApartmentSite.apartment_id.in_(ids))
    ):
        directory.site_names[apartment_id].append(site_name)
        if _usable(clean(site_name)):
            directory.sites[clean(site_name)].add(apartment_id)
    for apartment_id, phone in (
        db.session.query(ApartmentResident.apartment_id, Employee.phone_number)
        .join(Employee, Employee.id == ApartmentResident.employee_id)
        .filter(ApartmentResident.apartment_id.in_(ids), ApartmentResident.move_out_date.is_(None))
    ):
        if normalize_phone(phone):
            directory.phones[normalize_phone(phone)].add(apartment_id)
    return directory


def _named(text: str, names: Dict[str, Set[UUID]]) -> Set[UUID]:
    """Apartments named in ``text`` (already clean). A name inside a longer one
    that is also there does not count: "הרצל 12 דירה 4" is not "הרצל 12"."""
    found = [
        # Hebrew glues its prefixes on: "בהרצל 12", "ולהרצל 12".
        (match.span(1), ids)
        for name, ids in names.items()
        for match in re.finditer(rf'(?<!\w)[ובלמהשכ]{{0,2}}({re.escape(name)})(?!\w)', text)
    ]
    result: Set[UUID] = set()
    for (start, end), ids in found:
        if not any(s <= start and end <= e and e - s > end - start for (s, e), _ in found):
            result |= ids
    return result


def _only(ids: Set[UUID]) -> Optional[UUID]:
    return next(iter(ids)) if len(ids) == 1 else None


def match(directory: Directory, *, text=None, sender_phone=None, category=None, linked=None, linked_by=None,
          model_apartment_id=None, model_confidence=0.0, context_apartment_id=None) -> Match:
    """``linked``: the apartment of the quoted message or of the same album."""
    words = clean(text)
    named = _named(words, directory.names)
    if named:
        # Several apartments in one message: a person decides.
        return Match(_only(named), TEXT, True) if len(named) == 1 else Match(several=True)
    if linked:
        return Match(linked, linked_by, True)
    if model_apartment_id and model_confidence >= MIN_MODEL_CONFIDENCE:
        return Match(model_apartment_id, MODEL, True)
    by_site = _only(_named(words, directory.sites))
    if by_site:
        return Match(by_site, SITE, True)
    by_sender = _only(directory.phones.get(normalize_phone(sender_phone or ''), set()))
    if by_sender:
        # Whoever reports a problem usually means home; a receipt could be for anywhere.
        return Match(by_sender, SENDER, category != EXPENSE)
    if model_apartment_id:
        return Match(model_apartment_id, MODEL, False)
    if context_apartment_id:
        return Match(context_apartment_id, CONTEXT, False)
    return Match()
