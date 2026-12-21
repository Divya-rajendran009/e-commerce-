import io
import json
import os
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import User

URLOPEN = "apps.customer_services.address_lookup.urllib.request.urlopen"


def place(kind, name, longitude=77.4768, latitude=10.0104, **properties):
    return {"geometry": {"coordinates": [longitude, latitude]}, "properties": {
        "type": kind, "name": name, "countrycode": "IN", "city": "Theni", "county": "Theni", "state": "Tamil Nadu", "postcode": "625531", **properties}}


class AddressLookupTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = APIClient()
        self.client.force_authenticate(User.objects.create_user(phone="9876543210", password="1"))

    def lookup(self, features=None, error=None, client=None, **payload):
        reply = io.BytesIO(json.dumps({"features": features or []}).encode())
        with mock.patch(URLOPEN, side_effect=error, return_value=reply) as self.urlopen:
            return (client or self.client).post("/api/v1/address-lookup/", {"latitude": "10.010400", "longitude": "77.476800", **payload}, format="json", secure=True)

    def test_fills_street_area_city_and_pin(self):
        response = self.lookup([place("street", "Madurai Road", locality="Bangalamedu", district="Allinagaram")])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"found": True, "street": "Madurai Road", "area": "Bangalamedu, Allinagaram", "city": "Theni", "state": "Tamil Nadu", "pin_code": "625531"})

    def test_uses_the_area_name_and_ignores_streets_that_are_far_away(self):
        response = self.lookup([place("district", "Unjampatti"), place("street", "Far Street", latitude=10.0150, district="Unjampatti")])
        self.assertEqual((response.data["area"], response.data["street"]), ("Unjampatti", ""))

    def test_missing_or_odd_details_are_left_blank(self):
        response = self.lookup([place("house", "Shop", city=None, state=None, postcode="62553")])
        self.assertEqual((response.data["city"], response.data["state"], response.data["pin_code"]), ("Theni", "", ""))

    def test_places_outside_india_and_empty_results_are_not_found(self):
        self.assertFalse(self.lookup([place("street", "Main St", countrycode="US")]).data["found"])
        self.assertFalse(self.lookup([], latitude="11.0").data["found"])

    def test_a_failed_lookup_is_not_an_error_and_is_tried_again(self):
        self.assertEqual(self.lookup(error=OSError("down")).data["found"], False)
        self.assertTrue(self.lookup([place("street", "Madurai Road")]).data["found"])

    def test_repeat_lookups_use_the_saved_answer(self):
        self.lookup([place("street", "Madurai Road")])
        self.assertTrue(self.lookup().data["found"])
        self.urlopen.assert_not_called()

    def test_only_coordinates_are_sent(self):
        self.lookup([place("street", "Madurai Road")])
        request = self.urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("?lat=10.0104&lon=77.4768&lang=en&limit=5"))
        self.assertEqual(request.headers, {"User-agent": "grocery-checkout-address-lookup/1.0"})

    def test_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"ADDRESS_LOOKUP_URL": "off"}):
            self.assertFalse(self.lookup([place("street", "Madurai Road")]).data["found"])
        self.urlopen.assert_not_called()

    def test_needs_sign_in_and_valid_coordinates_and_is_limited(self):
        self.assertEqual(self.lookup(client=APIClient()).status_code, 401)
        for bad in ["", "abc", "91", "nan"]:
            self.assertEqual(self.lookup(latitude=bad).status_code, 400, bad)
        self.assertEqual([self.lookup().status_code for _ in range(20)][-1], 429)
