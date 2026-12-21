from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def start_expiry(apps, schema_editor):
    """Switch on 30-day expiry. Money already in wallets gets a full 30 days from today."""
    ReferralProgram = apps.get_model("referrals", "ReferralProgram")
    WalletLedger = apps.get_model("referrals", "WalletLedger")
    ReferralProgram.objects.filter(wallet_expiry_days__isnull=True).update(wallet_expiry_days=30)
    program = ReferralProgram.objects.filter(pk=1).first()
    days = program.wallet_expiry_days if program else 30
    WalletLedger.objects.filter(amount__gt=0, expires_at__isnull=True).update(expires_at=timezone.now() + timedelta(days=days))


class Migration(migrations.Migration):
    dependencies = [("referrals", "0010_wallet_expiry_and_minimum")]
    operations = [migrations.RunPython(start_expiry, migrations.RunPython.noop)]
