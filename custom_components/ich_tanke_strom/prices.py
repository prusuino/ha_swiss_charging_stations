"""Ad-hoc charging prices from the tariffs of the ich-tanke-strom.ch API.

Operators deliver their tariffs to the charging-station registry of the Swiss
Federal Office of Energy over OCPI; a connector names the tariffs that apply
to it. Only tariffs the operator marks as AD_HOC_PAYMENT are taken: they are
the prices for paying on the spot, the ones ich-tanke-strom.ch itself shows.
Tariffs without a type, or of the type REGULAR, are contract prices of the
operator and are left out.

The tariffs are raw billing data, so they are turned into what a driver
pays:

- amounts are mostly net of VAT and are shown including it. Operators
  declare this in two ways: tax_included "NO", with or without a rate on the
  price components, or a rate on the components while tax_included says
  "N/A". Both count as net; without a rate the Swiss standard rate is used.
  Only a tariff without any of the two is taken as it is;
- a time fee is priced per hour and shown per minute, with the time from
  which it is charged where the tariff has a free period first;
- a tariff can change over the day or the week: the price valid right now
  is shown;
- a parking fee, charged while the car is plugged in without charging, is
  also priced per hour and is shown per minute, marked as such.

The result is a short text such as
"0.48 CHF/kWh + 0.50 CHF/Min (> 1h) + parking 0.10 CHF/Min (> 30 min)",
which price_parts() reads back into numbers.

One cache shared by every config entry reads the tariffs at most every
PRICE_MAX_AGE_HOURS, and only best effort: a failure must never break a
status refresh.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .ocpi import MAX_PAGES, OCPI_BASE_URL, OcpiCache, async_read_page, get_ocpi_cache

_LOGGER = logging.getLogger(__name__)

TARIFFS_URL = OCPI_BASE_URL + "tariffs?limit=1000"
PRICE_MAX_AGE_HOURS = 6
# After a failed read the tariffs are asked for again after this long.
PRICE_RETRY_MINUTES = 15
AD_HOC = "AD_HOC_PAYMENT"
CURRENCY = "CHF"
# Swiss standard VAT rate, for net tariffs that name no rate.
STANDARD_VAT_PERCENT = 8.1
# Opening hours and tariffs of Swiss charge points are in Swiss local time.
_ZONE = ZoneInfo("Europe/Zurich")
_WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
# The price text of a tariff is worked out again when this many minutes have
# passed, so that a tariff that changes over the day is followed.
_TEXT_MINUTES = 5

_DATA_KEY = f"{DOMAIN}_price_cache"


_NUMBER = r"(\d+(?:[.,]\d+)?)"
_PER_KWH = re.compile(_NUMBER + r"\s*CHF/kWh", re.I)
_AFTER = r"(?:\s*\(>\s*" + _NUMBER + r"\s*(h|min)\))?"
# The fee while charging; not the one marked as a parking fee.
_PER_MINUTE = re.compile(r"(?<!parking )(?<![\d.,])" + _NUMBER + r"\s*CHF/Min" + _AFTER, re.I)
_PARKING = re.compile(r"parking\s+" + _NUMBER + r"\s*CHF/Min" + _AFTER, re.I)
_PER_SESSION = re.compile(_NUMBER + r"\s*CHF/charge", re.I)


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _after_minutes(match: re.Match[str] | None) -> int | None:
    if not match or not match.group(2):
        return None
    return round(_number(match.group(2)) * (60 if match.group(3).lower() == "h" else 1))


def price_parts(text: str | None) -> dict[str, float | int | None]:
    """The numbers in a published price text such as
    "0.69 CHF/kWh + 0.25 CHF/Min (> 1h) + 1 CHF/charge + parking 0.10 CHF/Min (> 30 min)".

    per_kwh: the energy price; per_minute: the time fee while charging,
    charged from per_minute_after_minutes on (None = from the start);
    per_session: the fee per charging session; parking_per_minute: the fee
    while the car is plugged in without charging, from
    parking_after_minutes on. A part the text does not name is None."""
    text = text or ""
    energy = _PER_KWH.search(text)
    minute = _PER_MINUTE.search(text)
    session = _PER_SESSION.search(text)
    parking = _PARKING.search(text)
    return {
        "per_kwh": _number(energy.group(1)) if energy else None,
        "per_minute": _number(minute.group(1)) if minute else None,
        "per_minute_after_minutes": _after_minutes(minute),
        "per_session": _number(session.group(1)) if session else None,
        "parking_per_minute": _number(parking.group(1)) if parking else None,
        "parking_after_minutes": _after_minutes(parking),
    }


def energy_price(text: str | None) -> float | None:
    """The price per kWh in a published price text, None if it names none."""
    return price_parts(text)["per_kwh"]


def _number_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _applies_now(restrictions: dict[str, Any] | None, now: datetime) -> bool:
    """True when a tariff element applies at this moment to a session that
    is just starting. An element limited to a minimum power or current is one
    tier of a tariff by charging speed; which tier a car reaches is not known
    here, so the element without that limit is the one shown."""
    r = restrictions or {}
    if r.get("min_power") is not None or r.get("min_current") is not None:
        return False
    days = r.get("day_of_week")
    if days and _WEEKDAYS[now.weekday()] not in days:
        return False
    start, end = r.get("start_time"), r.get("end_time")
    if start and end:
        clock = now.strftime("%H:%M")
        inside = start <= clock < end if start <= end else (clock >= start or clock < end)
        if not inside:
            return False
    day = now.strftime("%Y-%m-%d")
    if r.get("start_date") and day < str(r["start_date"]):
        return False
    return not (r.get("end_date") and day >= str(r["end_date"]))


def _from_start(restrictions: dict[str, Any] | None) -> bool:
    """False for an element that only applies later in a session."""
    r = restrictions or {}
    return not (_number_or_none(r.get("min_duration")) or 0) > 0 and not (_number_or_none(r.get("min_kwh")) or 0) > 1


def _after_text(seconds: float) -> str:
    """" (> 1h)" / " (> 45 min)" for a fee that starts later, else nothing."""
    minutes = round(seconds / 60)
    if minutes <= 0:
        return ""
    return f" (> {minutes // 60}h)" if minutes % 60 == 0 else f" (> {minutes} min)"


def tariff_text(tariff: dict[str, Any], now: datetime | None = None) -> str | None:
    """The price of an ad-hoc tariff as a driver pays it right now, e.g.
    "0.48 CHF/kWh + 0.50 CHF/Min (> 1h) + 1 CHF/charge + parking 0.10 CHF/Min".
    None when the tariff is not in Swiss francs, not valid now or names no
    amount for charging."""
    now = (now or datetime.now(_ZONE)).astimezone(_ZONE)
    if tariff.get("currency") != CURRENCY:
        return None
    stamp = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if tariff.get("start_date_time") and stamp < str(tariff["start_date_time"]):
        return None
    if tariff.get("end_date_time") and stamp >= str(tariff["end_date_time"]):
        return None
    declared = tariff.get("tax_included")
    energy = minute = session = parking = None
    after_seconds = free_seconds = parking_after = parking_free = 0.0
    for element in tariff.get("elements") or []:
        if not isinstance(element, dict):
            continue
        restrictions = element.get("restrictions") or {}
        if not _applies_now(restrictions, now):
            continue
        for component in element.get("price_components") or []:
            price = _number_or_none(component.get("price"))
            if price is None:
                continue
            vat = _number_or_none(component.get("vat"))
            if declared == "NO":
                price *= 1 + (vat if vat is not None else STANDARD_VAT_PERCENT) / 100
            elif declared != "YES" and vat:
                price *= 1 + vat / 100
            kind = component.get("type")
            if kind == "ENERGY" and energy is None and _from_start(restrictions):
                energy = price
            elif kind == "FLAT" and session is None and price > 0 and _from_start(restrictions):
                session = price
            elif kind == "TIME" and minute is None:
                if price > 0:
                    minute = price / 60  # priced per hour
                    after_seconds = _number_or_none(restrictions.get("min_duration")) or free_seconds
                else:
                    # A free first period: the fee of a later element starts after it.
                    free_seconds = _number_or_none(restrictions.get("max_duration")) or free_seconds
            elif kind == "PARKING_TIME" and parking is None:
                if price > 0:
                    parking = price / 60  # priced per hour as well
                    parking_after = _number_or_none(restrictions.get("min_duration")) or parking_free
                else:
                    parking_free = _number_or_none(restrictions.get("max_duration")) or parking_free
    if minute is not None and round(minute, 2) <= 0:
        minute = None
    if not ((energy or 0) > 0 or minute or session):
        return None
    parts = []
    if energy is not None:
        parts.append(f"{energy:.2f} CHF/kWh")
    if minute:
        parts.append(f"{minute:.2f} CHF/Min" + _after_text(after_seconds))
    if session:
        parts.append(f"{round(session, 2):g} CHF/charge")
    if parking is not None and round(parking, 2) > 0:
        parts.append(f"parking {parking:.2f} CHF/Min" + _after_text(parking_after))
    return " + ".join(parts)


class PriceCache:
    """One instance per HA instance, shared by every config entry."""

    def __init__(self) -> None:
        # (country code, party id, tariff id) -> ad-hoc tariff
        self._tariffs: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._texts: dict[tuple[Any, ...], tuple[int, str | None]] = {}
        self._ocpi: OcpiCache | None = None
        self._fetched_at: datetime | None = None
        self._failed_at: datetime | None = None
        self._lock = asyncio.Lock()

    @property
    def tariffs(self) -> int:
        """Number of ad-hoc tariffs read."""
        return len(self._tariffs)

    async def async_ensure_fresh(self, hass: HomeAssistant) -> None:
        """Refresh the cache if stale. Best-effort: on failure the previous
        (possibly empty) data stays in place and the read is retried after
        PRICE_RETRY_MINUTES."""
        async with self._lock:
            self._ocpi = get_ocpi_cache(hass)
            if self._fetched_at and datetime.now() - self._fetched_at < timedelta(hours=PRICE_MAX_AGE_HOURS):
                return
            if self._failed_at and datetime.now() - self._failed_at < timedelta(minutes=PRICE_RETRY_MINUTES):
                return
            try:
                # The connectors that name the tariffs come with the locations.
                await self._ocpi.async_ensure_fresh(hass)
                tariffs: dict[tuple[Any, ...], dict[str, Any]] = {}
                url: str | None = TARIFFS_URL
                for _ in range(MAX_PAGES):
                    if not url:
                        break
                    data, url = await async_read_page(hass, url)
                    for tariff in data:
                        if isinstance(tariff, dict) and tariff.get("type") == AD_HOC:
                            tariffs[(tariff.get("country_code"), tariff.get("party_id"), tariff.get("id"))] = tariff
                self._tariffs, self._texts = tariffs, {}
                self._fetched_at, self._failed_at = datetime.now(), None
                _LOGGER.debug("Price data refreshed: %d ad-hoc tariffs", len(tariffs))
            except Exception:  # noqa: BLE001 - price lookup is an optional extra, never break a refresh
                # Back off after a failure too — without this, an outage of
                # the price source would add a failing extra request to every
                # 5-minute status refresh. One log entry per outage.
                if self._failed_at is None:
                    _LOGGER.warning("Fetching charging price data failed; prices unavailable", exc_info=True)
                self._failed_at = datetime.now()

    def _text(self, key: tuple[Any, ...], now: datetime) -> str | None:
        bucket = int(now.timestamp() // (_TEXT_MINUTES * 60))
        kept = self._texts.get(key)
        if kept is None or kept[0] != bucket:
            kept = (bucket, tariff_text(self._tariffs[key], now))
            self._texts[key] = kept
        return kept[1]

    def lookup(self, evse_id: str | None, charging_station_id: str | None = None) -> str | None:
        """Price text for one charge point, or None if its operator publishes
        no ad-hoc tariff for it. The tariffs belong to charge points, so the
        site id is not used."""
        if not evse_id or self._ocpi is None or not self._tariffs:
            return None
        now = datetime.now(_ZONE)
        for key in self._ocpi.tariff_keys(evse_id):
            if key in self._tariffs:
                text = self._text(key, now)
                if text:
                    return text
        return None


def get_price_cache(hass: HomeAssistant) -> PriceCache:
    if _DATA_KEY not in hass.data:
        hass.data[_DATA_KEY] = PriceCache()
    result: PriceCache = hass.data[_DATA_KEY]
    return result


def annotate_prices(cache: PriceCache, stations: dict[str, dict[str, Any]]) -> None:
    """Attach a `price` key to every station dict (None when unknown)."""
    for station in stations.values():
        station["price"] = cache.lookup(station.get("evse_id"), station.get("charging_station_id"))
