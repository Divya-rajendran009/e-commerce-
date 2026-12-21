from decimal import Decimal
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.catalog.models import Category, Product

from . import invoices
from .invoices import get_invoice
from .services import place_order


class SavingsTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(phone="9000000010", password="1")
        self.category = Category.objects.create(name="Care", slug="savings-care")
        self.client = APIClient()
        self.client.force_authenticate(self.customer)

    def product(self, sku, price, **fields):
        return Product.objects.create(name=sku, slug=sku.lower(), sku=sku, category=self.category, stock=50, price=Decimal(price), **{k: Decimal(v) if isinstance(v, str) else v for k, v in fields.items()})

    def payload(self, *lines):
        return dict(customer_name="Test", phone="9000000010", address="1 Test Street", delivery_pin_code="625531",
                    items=[{"product_id": product.pk, "quantity": quantity} for product, quantity in lines])

    def test_which_price_is_compared_against(self):
        cases = [
            (dict(price="150", mrp="160"), 1, (Decimal("160"), True)),
            (dict(price="150", mrp="150"), 1, (Decimal("150"), True)),
            (dict(price="150", mrp="160", mrp_is_sample=True), 1, (None, False)),
            (dict(price="150", mrp="200", mrp_is_sample=True, regular_price="170"), 1, (Decimal("170"), False)),
            (dict(price="150", regular_price="140"), 1, (None, False)),
            (dict(price="150"), 1, (None, False)),
            (dict(price="150", wholesale_price="120", wholesale_min_quantity=5), 5, (Decimal("150"), False)),
            (dict(price="150", mrp="160", wholesale_price="120", wholesale_min_quantity=5), 5, (Decimal("160"), True)),
        ]
        for index, (fields, quantity, expected) in enumerate(cases):
            self.assertEqual(self.product(f"P{index}", **fields).list_price_for(quantity), expected, fields)

    def test_quote_order_and_invoice_agree_and_keep_the_price_of_the_day(self):
        real, sample = self.product("REAL", "150", mrp="195"), self.product("SAMPLE", "100", mrp="500", mrp_is_sample=True)
        regular = self.product("REGULAR", "90", regular_price="100")
        lines = [(real, 4), (sample, 1), (regular, 5)]
        quote = self.client.post("/api/v1/orders/quote/", {"items": self.payload(*lines)["items"], "delivery_pin_code": "625531"}, format="json", secure=True).data
        order = place_order(customer=self.customer, payload=self.payload(*lines))
        self.assertEqual((order.list_total, order.subtotal, order.total_savings), (Decimal("1380"), Decimal("1150"), Decimal("230")))
        self.assertEqual((Decimal(quote["list_total"]), Decimal(quote["total_savings"])), (Decimal("1380"), Decimal("230")))
        Product.objects.update(mrp=999, regular_price=999, mrp_is_sample=False)
        data = self.client.get(f"/api/v1/orders/{order.pk}/", secure=True).data
        self.assertEqual((data["list_total"], data["total_savings"]), ("1380.00", "230.00"))
        self.assertEqual([(i["list_price"], i["list_price_is_mrp"]) for i in data["items"]], [("195.00", True), (None, False), ("100.00", False)])
        snapshot = get_invoice(order).snapshot
        self.assertEqual((Decimal(snapshot["list_total"]), Decimal(snapshot["savings"])), (Decimal("1380"), Decimal("230")))
        self.assertEqual([i["list_price"] for i in snapshot["items"]], ["195.00", "", "100.00"])

    def invoice_text(self, order):
        text = []
        paragraph = invoices.Paragraph
        with mock.patch.object(invoices, "Paragraph", side_effect=lambda value, style: text.append(value) or paragraph(value, style)):
            get_invoice(order)
        return text

    def test_invoice_shows_mrp_price_and_saving(self):
        order = place_order(customer=self.customer, payload=self.payload((self.product("REAL", "150", mrp="195"), 4), (self.product("REGULAR", "90", regular_price="100"), 5)))
        text = self.invoice_text(order)
        for expected in ["MRP", "YOUR PRICE", "₹195.00", "₹150.00", "₹100.00<br/>(regular price)", "Actual price", "₹1,280.00", "-₹230.00", "Final price", "You save ₹230.00 on this order"]:
            self.assertIn(expected, text)

    def test_invoice_claims_no_saving_when_there_is_none(self):
        order = place_order(customer=self.customer, payload=self.payload((self.product("SAMPLE", "400", mrp="500", mrp_is_sample=True), 1)))
        text = self.invoice_text(order)
        self.assertFalse([line for line in text if "You save" in line or "500" in line])
