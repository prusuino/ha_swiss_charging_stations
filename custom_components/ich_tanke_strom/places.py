"""Places by name, out of the nationwide list of charging sites.

The assistant is asked for a town, a postal code or a site ("Olten", "4600",
"Raststätte Würenlos"). The addresses of the sites themselves tell where that
is, so no other service has to be asked.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

from .coordinator import haversine_km

# Sites of the same name further apart than this are two places: there is a
# Buchs in the cantons of Aargau, Zurich and St. Gallen.
SAME_PLACE_KM = 8.0

# Towns the sites name in another language than the user may.
_OTHER_NAMES = {
    "geneva": "geneve",
    "genf": "geneve",
    "ginevra": "geneve",
    "basle": "basel",
    "bale": "basel",
    "basilea": "basel",
    "berne": "bern",
    "berna": "bern",
    "zurigo": "zurich",
    "lucerne": "luzern",
    "lucerna": "luzern",
    "bienne": "biel",
    "freiburg": "fribourg",
    "friborgo": "fribourg",
    "neuenburg": "neuchatel",
    "losanna": "lausanne",
    "saint gall": "st gallen",
    "saint gallen": "st gallen",
    "sankt gallen": "st gallen",
    "san gallo": "st gallen",
    "coire": "chur",
    "coira": "chur",
    "sitten": "sion",
    "siders": "sierre",
    "soleure": "solothurn",
    "soletta": "solothurn",
    "schaffhouse": "schaffhausen",
    "sciaffusa": "schaffhausen",
    "winterthour": "winterthur",
    "thoune": "thun",
    "brigue": "brig",
    "viege": "visp",
}


@dataclass(frozen=True)
class Place:
    """Where the sites found by a name are."""

    name: str
    latitude: float
    longitude: float
    sites: int


def plain(text: Any) -> str:
    """A name for comparing: lower case, without accents and punctuation."""
    folded = unicodedata.normalize("NFKD", str(text or "").casefold())
    letters = "".join(char for char in folded if not unicodedata.combining(char))
    name = " ".join(re.sub(r"[^a-z0-9]+", " ", letters).split())
    return _OTHER_NAMES.get(name, name)


def _towns(city: Any) -> set[str]:
    """The names a site gives its town, "Biel/Bienne" and "8049 Zürich" taken apart."""
    names = {plain(re.sub(r"^\d{4}\s+", "", part.strip())) for part in str(city or "").split("/")}
    return {name for name in names | {plain(city)} if name}


def _matches(sites: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """The sites a query means: by postal code, by town, by the beginning of
    the town's name, and at last by the name or street of the site."""
    code = re.match(r"\s*(\d{4})\b", query)
    if code and (found := [site for site in sites if str(site.get("postal_code") or "").strip() == code[1]]):
        return found
    wanted = plain(re.sub(r"^\s*\d{4}\s+", "", query))
    if not wanted:
        return []
    if found := [site for site in sites if wanted in _towns(site.get("city"))]:
        return found
    if found := [site for site in sites if any(town.startswith(f"{wanted} ") for town in _towns(site.get("city")))]:
        return found
    words = wanted.split()
    for site in sites:
        there = plain(f"{site.get('name')} {site.get('address')} {site.get('city')}").split()
        if all(any(part.startswith(word) for part in there) for word in words):
            found.append(site)
    if found:
        return found
    # "Zürich HB": more than the town, but no site is called that.
    for count in range(len(words) - 1, 0, -1):
        town = plain(" ".join(words[:count]))
        if found := [site for site in sites if town in _towns(site.get("city"))]:
            return found
    return []


def _point(site: dict[str, Any]) -> tuple[float, float] | None:
    """Where a site is; None for the few whose coordinates are not in Switzerland."""
    try:
        lat, lon = float(site["coordinates"]["latitude"]), float(site["coordinates"]["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    return (lat, lon) if 45.7 < lat < 47.9 and 5.9 < lon < 10.6 else None


def find_places(sites: Iterable[dict[str, Any]], query: str) -> list[Place]:
    """The places a name stands for, the one with the most sites first."""
    groups: list[list[tuple[float, float, dict[str, Any]]]] = []
    for site in _matches(list(sites), query):
        if (point := _point(site)) is None:
            continue
        for group in groups:
            if haversine_km(*point, group[0][0], group[0][1]) <= SAME_PLACE_KM:
                group.append((*point, site))
                break
        else:
            groups.append([(*point, site)])
    places = []
    for group in sorted(groups, key=len, reverse=True):
        # The postal code only where it tells places of the same name apart.
        keys = ("postal_code", "city") if len(groups) > 1 else ("city",)
        names = Counter(" ".join(str(site.get(key) or "").strip() for key in keys).strip() for _, _, site in group)
        places.append(
            Place(
                name=names.most_common(1)[0][0],
                latitude=median(lat for lat, _, _ in group),
                longitude=median(lon for _, lon, _ in group),
                sites=len(group),
            )
        )
    return places
