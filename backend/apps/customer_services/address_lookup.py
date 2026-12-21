"""Turn a map location into a postal address, to fill in the delivery address form.

Uses Photon (https://photon.komoot.io, OpenStreetMap data): free, no key, fair use only.
Called from the server so the map service receives nothing about the customer except the
coordinates. Set ADDRESS_LOOKUP_URL to another Photon server, or to "off" to disable it;
customers can then still type their address.
"""
import json
import logging
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from django.core.cache import cache
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://photon.komoot.io/reverse"
STREET_MAX_METRES = 120
CACHE_SECONDS = 24 * 60 * 60
EMPTY = {"found": False, "street": "", "area": "", "city": "", "state": "", "pin_code": ""}


def _metres(latitude, longitude, coordinates):
    other_longitude, other_latitude = coordinates
    x = math.radians(other_longitude - longitude) * math.cos(math.radians(latitude))
    return math.hypot(x, math.radians(other_latitude - latitude)) * 6371000


def parse_places(features, latitude, longitude):
    """Photon lists the nearest places first. Area, city and PIN come from the nearest one."""
    places = [feature for feature in features if feature.get("properties", {}).get("countrycode") == "IN"]
    if not places:
        return dict(EMPTY)
    nearest = places[0]["properties"]
    areas = [nearest.get("locality"), nearest.get("district")]
    if nearest.get("type") in {"district", "locality"}:
        areas.insert(0, nearest.get("name"))
    street = ""
    for feature in places:
        properties = feature["properties"]
        name = properties.get("name") if properties.get("type") == "street" else properties.get("street")
        if name and _metres(latitude, longitude, feature["geometry"]["coordinates"]) <= STREET_MAX_METRES:
            street = name
            break
    pin_code = str(nearest.get("postcode") or "").replace(" ", "")
    return {
        "found": True,
        "street": street[:120],
        "area": ", ".join(dict.fromkeys(area for area in areas if area))[:120],
        "city": (nearest.get("city") or nearest.get("county") or "")[:100],
        "state": (nearest.get("state") or "")[:100],
        "pin_code": pin_code if re.fullmatch(r"[1-9][0-9]{5}", pin_code) else "",
    }


def lookup_address(latitude, longitude):
    """Return the address parts for a location; ``found`` is False when there is nothing useful."""
    url = os.getenv("ADDRESS_LOOKUP_URL") or DEFAULT_URL
    if url == "off":
        return dict(EMPTY)
    latitude, longitude = round(float(latitude), 5), round(float(longitude), 5)  # about 1 metre
    key = f"address-lookup:{latitude}:{longitude}"
    address = cache.get(key)
    if address is None:
        query = urllib.parse.urlencode({"lat": latitude, "lon": longitude, "lang": "en", "limit": 5})
        request = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "grocery-checkout-address-lookup/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=6) as response:  # nosec B310 - address set by the store, not the customer
                address = parse_places(json.load(response).get("features") or [], latitude, longitude)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("Address lookup failed: %s", type(error).__name__)  # never log the location
            return dict(EMPTY)
        cache.set(key, address, CACHE_SECONDS)
    return address


class AddressLookupSerializer(serializers.Serializer):
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180)


class AddressLookupView(APIView):
    """POST, not GET, so a customer's location never ends up in a web address or access log."""
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "address_lookup"
    serializer_class = AddressLookupSerializer

    def post(self, request):
        serializer = AddressLookupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(lookup_address(**serializer.validated_data))
