"""Upgrade a real legacy settlement DB without issuing synthetic payment proofs."""

import os
import subprocess
import sys
from pathlib import Path


def test_legacy_settlement_backfill_preserves_reference_namespace(tmp_path):
    script = r"""
import sys
import django
from django.conf import settings

django.setup()
settings.DATABASES["default"]["NAME"] = sys.argv[1]
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from datetime import timedelta

before = [("billing", "0003_manualpayment_billing_payment_positive_amount")]
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
user = apps.get_model("accounts", "User").objects.create(username="migration-fixture")
org = apps.get_model("organizations", "Organization").objects.create(name="Migration fixture")
product = apps.get_model("catalog", "Product").objects.create(
    code="migration-product", name="Product"
)
offer = apps.get_model("billing", "Offer").objects.create(
    product=product, code="migration-offer", name="Offer", amount_irr=100, seat_limit=1
)
now = timezone.now()
subscription = apps.get_model("billing", "Subscription").objects.create(
    organization=org, product=product, offer=offer, starts_at=now, ends_at=now + timedelta(days=30)
)
order = apps.get_model("billing", "Order").objects.create(
    organization=org,
    offer=offer,
    created_by=user,
    idempotency_key=__import__("uuid").uuid4(),
    amount_irr=100,
    status="paid",
    subscription=subscription,
    confirmed_at=now,
    period_start=subscription.starts_at,
    period_end=subscription.ends_at,
)
payment = apps.get_model("billing", "ManualPayment").objects.create(
    order=order, confirmed_by=user, settlement_reference="migration-reference", amount_irr=100
)
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
apps = executor.loader.project_state().apps
claim = apps.get_model("billing", "SettlementClaim").objects.get()
assert claim.order_id == order.pk and claim.reference == "migration-reference"
assert apps.get_model("billing", "ManualPayment").objects.get(pk=payment.pk).amount_irr == 100
assert not apps.get_model("billing", "PaymentAuthorization").objects.exists()
assert not apps.get_model("integrations", "ServiceCredential").objects.exists()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "legacy-payment.sqlite3")],
        cwd=Path(__file__).resolve().parents[1],
        env=os.environ | {"DJANGO_SETTINGS_MODULE": "config.settings.test", "TEST_POSTGRES": "0"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
