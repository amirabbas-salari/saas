from unittest.mock import AsyncMock, patch

import pytest
from django.core.management import call_command
from django.db import connection

from apps.integrations.identities import bind_organization_identity
from apps.integrations.models import ProductSignal, ProductSignalReplay
from apps.integrations.product_signals import (
    configure_queue,
    deliver_product_signal,
    queue_name,
    routing_key,
)
from apps.organizations.services import change_membership

pytestmark = pytest.mark.django_db


@pytest.fixture
def mapped(org, feature, platform_operator):
    return bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="mapped-org",
    )


def test_binding_and_membership_changes_generate_minimal_product_signals(
    mapped, owner, membership, org
):
    ProductSignal.objects.all().delete()
    change_membership(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        is_active=False,
    )
    signal = ProductSignal.objects.get()
    assert signal.mapping_id == mapped.pk and signal.organization_version > 0
    assert "product." in routing_key(mapped) and str(org.pk) in queue_name(mapped)


@pytest.mark.asyncio
async def test_product_queue_binds_exact_product_and_organization(mapped, settings):
    settings.INTEGRATIONS_RABBITMQ_URL = "amqp://test:test@localhost:5672/"
    conn = AsyncMock()
    channel = AsyncMock()
    conn.channel.return_value = channel
    queue = AsyncMock()
    channel.declare_queue.return_value = queue
    with (
        patch("apps.integrations.product_signals.open_connection", return_value=conn),
        patch("apps.integrations.product_signals.close_connection", new_callable=AsyncMock),
    ):
        await configure_queue(mapped)
    queue.bind.assert_awaited_once()
    assert queue.bind.await_args.kwargs["routing_key"] == routing_key(mapped)
    assert "#" not in str(queue.bind.await_args)
    assert channel.declare_queue.call_count == 2


def test_product_delivery_confirm_retry_and_redacted_failure(mapped, settings, platform_operator):
    if connection.vendor != "postgresql":
        pytest.skip("product signal worker requires PostgreSQL")
    settings.INTEGRATIONS_OUTBOX_MAX_ATTEMPTS = 1
    sent = []

    def fail(mapping, envelope):
        sent.append(envelope)
        raise RuntimeError("sensitive transport error")

    assert deliver_product_signal(fail)
    signal = ProductSignal.objects.get()
    assert signal.failed_at and signal.last_error == "RuntimeError" and not signal.published_at
    assert set(sent[0]) == {
        "event_id",
        "type",
        "schema_version",
        "product_id",
        "organization_id",
        "organization_version",
        "occurred_at",
    }
    call_command("replay_product_signal", operator=platform_operator.username, event=signal.pk)
    assert ProductSignalReplay.objects.count() == 1
    assert deliver_product_signal(lambda mapping, envelope: sent.append(envelope))
    signal.refresh_from_db()
    assert signal.published_at and not signal.failed_at
    assert sent[0] == sent[1]
