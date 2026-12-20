import io
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import User

from .list_scan import ListScanError, catalogue_text, prepare_image
from .models import Category, Product


def photo(size=(2400, 1200), fmt="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format=fmt)
    return SimpleUploadedFile(f"list.{fmt.lower()}", buffer.getvalue(), content_type=f"image/{fmt.lower()}")


class ListScanTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        grocery = Category.objects.create(name="Staples", slug="staples")
        hidden = Category.objects.create(name="Hidden", slug="hidden", is_active=False)
        self.rice = Product.objects.create(category=grocery, name="Ponni Rice", slug="ponni-rice", sku="R1", pack_size="1 kg", price=60, stock=4)
        self.dal = Product.objects.create(category=grocery, name="Toor Dal", slug="toor-dal", sku="D1", pack_size="500 g", price=80, stock=10)
        self.sold_out = Product.objects.create(category=grocery, name="Sugar", slug="sugar", sku="S1", price=45, stock=0)
        self.hidden = Product.objects.create(category=hidden, name="Secret Oil", slug="secret-oil", sku="O1", price=200, stock=5)
        self.user = User.objects.create_user(phone="9876543210", password="S0mething-Strong!987")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def scan(self, claude_result, image=None):
        with mock.patch("apps.catalog.list_scan.read_list", return_value=claude_result) as read:
            response = self.client.post("/api/v1/list-scan/", {"image": image or photo()}, format="multipart", secure=True)
        return response, read

    def row(self, product_id, **extra):
        return {"written_text": "x", "item_name": "x", "quantity_text": "", "product_id": product_id, "packs": 1, "confidence": "high", **extra}

    def test_requires_sign_in(self):
        response = APIClient().post("/api/v1/list-scan/", {"image": photo()}, format="multipart", secure=True)
        self.assertEqual(response.status_code, 401)

    def test_matched_items_come_back_with_products_and_clamped_quantities(self):
        response, read = self.scan({"is_shopping_list": True, "items": [
            self.row(self.rice.pk, written_text="arisi 5kg", item_name="rice", quantity_text="5kg", packs=5),
            self.row(self.dal.pk, packs=2),
        ]})
        self.assertEqual(response.status_code, 200, response.data)
        rice, dal = response.data["items"]
        self.assertEqual((rice["status"], rice["product"]["id"], rice["quantity"]), ("matched", self.rice.pk, 4))  # only 4 in stock
        self.assertEqual(rice["written_text"], "arisi 5kg")
        self.assertEqual((dal["status"], dal["quantity"]), ("matched", 2))
        catalogue = read.call_args.args[1]
        self.assertIn("Ponni Rice", catalogue)
        self.assertNotIn("Sugar", catalogue)  # out of stock
        self.assertNotIn("Secret Oil", catalogue)  # inactive category

    def test_unavailable_or_invented_ids_never_become_matches(self):
        response, _ = self.scan({"is_shopping_list": True, "items": [
            self.row(self.hidden.pk, item_name="cooking oil"),
            self.row(self.sold_out.pk, item_name="sugar"),
            self.row(999999, item_name="dal"),
        ]})
        oil, sugar, dal = response.data["items"]
        self.assertEqual((oil["status"], oil["product"]), ("not_found", None))
        self.assertEqual((sugar["status"], sugar["product"]), ("not_found", None))
        self.assertEqual((dal["status"], dal["product"]["id"]), ("suggested", self.dal.pk))  # from catalogue search

    def test_low_confidence_match_is_only_a_suggestion(self):
        response, _ = self.scan({"is_shopping_list": True, "items": [self.row(self.rice.pk, confidence="low")]})
        self.assertEqual(response.data["items"][0]["status"], "suggested")

    def test_photo_that_is_not_a_list(self):
        response, _ = self.scan({"is_shopping_list": False, "items": []})
        self.assertEqual(response.status_code, 422)

    def test_non_image_upload_is_rejected_before_calling_claude(self):
        bad = SimpleUploadedFile("list.jpg", b"not an image", content_type="image/jpeg")
        response, read = self.scan({"is_shopping_list": True, "items": []}, image=bad)
        self.assertEqual(response.status_code, 400)
        read.assert_not_called()

    def test_missing_file(self):
        response = self.client.post("/api/v1/list-scan/", {}, format="multipart", secure=True)
        self.assertEqual(response.status_code, 400)

    def test_service_errors_are_reported_kindly(self):
        with mock.patch("apps.catalog.list_scan.read_list", side_effect=ListScanError("not set up", status=503)):
            response = self.client.post("/api/v1/list-scan/", {"image": photo()}, format="multipart", secure=True)
        self.assertEqual((response.status_code, response.data["detail"]), (503, "not set up"))

    def test_image_is_resized_and_reencoded(self):
        import base64
        data = base64.b64decode(prepare_image(photo(size=(4000, 3000), fmt="PNG")))
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.format, "JPEG")
        self.assertLessEqual(max(image.size), 1600)

    def test_catalogue_text_escapes_separators(self):
        self.rice.name = "Rice | premium"
        self.assertIn(f"{self.rice.pk} | Rice / premium | ", catalogue_text([self.rice]))
