from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from apps.accounts.models import User
from .models import WalletLedger


def _unspent_credits(customer):
    """Replay the ledger and return [(entry, unspent amount)], soonest to expire first.

    Spending uses the money that expires soonest. A reversal takes back its own credit first.
    Anything spent beyond the balance is a debt that later credits pay off.
    """
    unspent = []
    debt = Decimal("0.00")
    for entry in WalletLedger.objects.filter(customer=customer).order_by("created_at", "pk"):
        if entry.amount > 0:
            paid = min(debt, entry.amount)
            debt -= paid
            unspent.append([entry, entry.amount - paid])
            continue
        target = entry.reversal_of_id
        if entry.transaction_type == "expiry":
            target = int(entry.idempotency_key.removeprefix("expiry:"))
        owed = -entry.amount
        for lot in sorted(unspent, key=lambda lot: (lot[0].pk != target, lot[0].expires_at is None, lot[0].expires_at or lot[0].created_at, lot[0].pk)):
            used = min(owed, lot[1])
            lot[1] -= used
            owed -= used
        debt += owed
    lots = [(entry, amount) for entry, amount in unspent if amount > 0]
    return sorted(lots, key=lambda lot: (lot[0].expires_at is None, lot[0].expires_at or lot[0].created_at, lot[0].pk))


@transaction.atomic
def expire_credits(customer, at=None):
    """Remove unspent money that has passed its expiry date. Safe to repeat."""
    at = at or timezone.now()
    if not WalletLedger.objects.filter(customer=customer, amount__gt=0, expires_at__lte=at).exists():
        return
    User.objects.select_for_update().get(pk=customer.pk)
    for entry, amount in _unspent_credits(customer):
        if entry.expires_at and entry.expires_at <= at:
            WalletLedger.objects.get_or_create(idempotency_key=f"expiry:{entry.pk}", defaults={
                "customer": customer, "amount": -amount, "transaction_type": "expiry", "level": entry.level,
                "description": "Wallet credit expired",
            })


def expire_all_credits(at=None):
    """Bring every customer's balance up to date, for store-wide totals."""
    at = at or timezone.now()
    in_credit = WalletLedger.objects.values("customer_id").annotate(total=Sum("amount")).filter(total__gt=0).values("customer_id")
    for customer in User.objects.filter(pk__in=in_credit, wallet_entries__amount__gt=0, wallet_entries__expires_at__lte=at).distinct():
        expire_credits(customer, at)


def balance(customer, at=None):
    """Money the customer can still use. Expired money is removed first."""
    expire_credits(customer, at)
    return WalletLedger.objects.filter(customer=customer).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")


def next_expiry(customer):
    """The money that expires soonest, as {"amount", "expires_at"}, or None. Amounts expiring on the same day are added up."""
    lots = [(entry, amount) for entry, amount in _unspent_credits(customer) if entry.expires_at]
    if not lots:
        return None
    first = lots[0][0].expires_at
    day = timezone.localdate(first)
    return {"amount": sum(amount for entry, amount in lots if timezone.localdate(entry.expires_at) == day), "expires_at": first}


@transaction.atomic
def restore_order_wallet(order, *, full=False):
    """Restore the wallet-funded share of cumulative recorded refunds, once."""
    if not order.wallet_amount:
        return
    User.objects.select_for_update().get(pk=order.customer_id)
    refunded = order.total if full else (order.refunds.filter(status="recorded").aggregate(total=Sum("amount"))["total"] or Decimal("0"))
    target = min(order.wallet_amount, (order.wallet_amount * refunded / order.total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if order.total else order.wallet_amount
    # Reopening re-reserves previously returned credit with a new redemption.
    # Net those debits against restores so each cancellation cycle refunds once.
    restored = WalletLedger.objects.filter(order=order).filter(
        Q(transaction_type="restore") | Q(transaction_type="redemption", idempotency_key__startswith="reopen:")
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    if target > restored:
        WalletLedger.objects.create(customer_id=order.customer_id, order=order, amount=target-restored,
            transaction_type="restore", description=f"Wallet refund for {order.order_number}",
            idempotency_key=f"restore:{order.pk}:{order.fulfilment_cycle}:{target}")
