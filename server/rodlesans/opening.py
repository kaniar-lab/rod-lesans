"""Une station est-elle ouverte à une heure donnée ?"""

from datetime import datetime
from zoneinfo import ZoneInfo

from rodlesans.models import OpeningHours

PARIS = ZoneInfo("Europe/Paris")


def is_open_at(hours: OpeningHours | None, when: datetime) -> bool | None:
    """True, False, ou None quand les horaires sont inconnus.

    Une heure sans fuseau est lue comme une heure de Paris.
    """
    if hours is None:
        return None
    if hours.always_open:
        return True

    local = when.replace(tzinfo=PARIS) if when.tzinfo is None else when.astimezone(PARIS)
    weekday = local.isoweekday()
    now = local.time()

    # Un créneau de la veille qui passe minuit couvre le début de la journée.
    yesterday = hours.days.get(7 if weekday == 1 else weekday - 1)
    if yesterday is not None and not yesterday.closed:
        if any(closing < opening and now < closing for opening, closing in yesterday.slots):
            return True

    today = hours.days.get(weekday)
    if today is None:
        return None
    if today.closed:
        return False
    if not today.slots:
        return None

    for opening, closing in today.slots:
        if opening == closing:
            return True
        if opening < closing and opening <= now < closing:
            return True
        if opening > closing and now >= opening:
            return True
    return False
