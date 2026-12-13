import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import connection, transaction
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditEntry
from apps.audit.policy import METADATA_FIELDS, public_metadata, validated_metadata
from apps.integrations.models import OutboxEvent
from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.services import (
    accept_invitation,
    create_organization,
    invite_existing_user,
    set_membership_access,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def history(org, owner, member):
    AuditEntry.objects.filter(
        organization=org
    ).delete()  # Isolated read fixtures, not a domain API.
    now = timezone.now().replace(microsecond=0)
    data = [
        (
            owner,
            "membership.changed",
            {"user_id": str(member.pk), "role": "member", "is_active": False},
        ),
        (None, "entitlement.revoked", {}),
        (owner, "seat.assigned", {"grant_id": str(uuid.uuid4()), "user_id": str(owner.pk)}),
    ]
    result = []
    for index, (actor, action, metadata) in enumerate(data):
        entry = AuditEntry.objects.create(
            organization=org, actor=actor, action=action, target_id=uuid.uuid4(), metadata=metadata
        )
        AuditEntry.objects.filter(pk=entry.pk).update(created_at=now + timedelta(seconds=index))
        entry.refresh_from_db()
        result.append(entry)
    return result


def list_url(org):
    return reverse("audit", args=[org.pk])


def detail_url(org, entry):
    return reverse("audit-entry", args=[org.pk, entry.pk])


def ids(response):
    assert response.status_code == 200
    return [entry["id"] for entry in response.data["results"]]


def test_audit_list_and_detail_contract(client, org, history):
    response = client.get(list_url(org))
    assert ids(response) == [str(entry.pk) for entry in reversed(history)]
    assert set(response.data) == {"count", "next", "previous", "results"}
    for entry in history:
        response = client.get(detail_url(org, entry))
        assert response.status_code == 200
        assert set(response.data) == {
            "id",
            "actor_id",
            "action",
            "target_id",
            "metadata",
            "created_at",
        }
        assert response.data["actor_id"] == entry.actor_id
        assert response.data["metadata"] == entry.metadata
        assert "no-store" in response["Cache-Control"]
    assert "no-store" in client.get(list_url(org))["Cache-Control"]


@pytest.mark.parametrize("field,index", [("action", 0), ("actor_id", 0), ("target_id", 2)])
def test_exact_filters(client, org, history, field, index):
    value = getattr(history[index], field)
    response = client.get(list_url(org), {field: str(value)})
    expected = [str(entry.pk) for entry in reversed(history) if getattr(entry, field) == value]
    assert ids(response) == expected


def test_filters_compose_with_and(client, org, history, owner):
    first, _, last = history
    assert ids(
        client.get(
            list_url(org),
            {
                "action": last.action,
                "actor_id": str(owner.pk),
                "target_id": str(last.target_id),
                "created_after": first.created_at.isoformat(),
                "created_before": (last.created_at + timedelta(seconds=1)).isoformat(),
                "system_only": "false",
            },
        )
    ) == [str(last.pk)]
    assert (
        ids(client.get(list_url(org), {"action": last.action, "target_id": str(first.target_id)}))
        == []
    )


def test_time_bounds_inclusive_lower_exclusive_upper(client, org, history):
    response = client.get(
        list_url(org),
        {
            "created_after": history[0].created_at.isoformat(),
            "created_before": history[2].created_at.isoformat(),
        },
    )
    assert ids(response) == [str(history[1].pk), str(history[0].pk)]
    offset_time = history[1].created_at.isoformat().replace("+00:00", "Z")
    assert ids(client.get(list_url(org), {"created_after": offset_time})) == [
        str(history[2].pk),
        str(history[1].pk),
    ]
    from datetime import timezone as datetime_timezone

    offset_time = (
        history[1].created_at.astimezone(datetime_timezone(timedelta(hours=2))).isoformat()
    )
    assert ids(client.get(list_url(org), {"created_before": offset_time})) == [str(history[0].pk)]


def test_system_only_filters(client, org, history):
    assert ids(client.get(list_url(org), {"system_only": "true"})) == [str(history[1].pk)]
    assert ids(client.get(list_url(org), {"system_only": "false"})) == [
        str(history[2].pk),
        str(history[0].pk),
    ]


@pytest.mark.parametrize(
    "query",
    [
        {"actor_id": str(uuid.uuid4())},
        {"target_id": str(uuid.uuid4())},
        {"action": "future.event"},
    ],
)
def test_well_formed_unknown_matches_are_empty_not_lookup_errors(client, org, history, query):
    assert ids(client.get(list_url(org), query)) == []


@pytest.mark.parametrize(
    "query",
    [
        {"actor_id": "wrong"},
        {"target_id": "wrong"},
        {"actor_id": ""},
        {"action": ""},
        {"action": "seat"},
        {"action": "Seat.Assigned"},
        {"action": "seat.assigned "},
        {"action": "x." + "a" * 100},
        {"action": "seat.assigned\n"},
        {"system_only": "1"},
        {"system_only": "yes"},
        {"system_only": "TRUE"},
        {"system_only": ""},
        {"system_only": "true", "actor_id": str(uuid.uuid4())},
        {"created_after": "2026-11-30T12:00:00"},
        {"created_before": "2026-11-30"},
        {"created_before": "2026-99-99T00:00:00Z"},
        {"created_after": "not-a-date"},
        {"created_after": "2026-11-30T00:00:00Z", "created_before": "2026-11-30T00:00:00Z"},
        {"created_after": "2026-12-01T00:00:00Z", "created_before": "2026-11-30T00:00:00Z"},
        {"organization_id": str(uuid.uuid4())},
        {"ordering": "actor__password"},
        {"metadata__password": "secret"},
        {"search": "something"},
        {"page_size": 999},
    ],
)
def test_invalid_queries_are_400_and_non_cacheable(client, org, query):
    response = client.get(list_url(org), query)
    assert response.status_code == 400
    assert isinstance(response.data, dict)
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize(
    "query",
    [
        "action=seat.assigned&action=seat.released",
        "page=1&page=2",
        "system_only=true&system_only=false",
    ],
)
def test_duplicate_query_parameters_are_rejected(client, org, query):
    assert client.get(list_url(org) + "?" + query).status_code == 400


@pytest.mark.parametrize(
    "identity", ["anonymous", "outsider", "superuser", "inactive_user", "inactive_membership"]
)
def test_tenant_guard_runs_before_filters_and_resource_lookup(
    client, org, history, owner, outsider, platform_operator, identity
):
    actor = {"anonymous": None, "outsider": outsider, "superuser": platform_operator}.get(
        identity, owner
    )
    if identity == "inactive_user":
        type(owner).objects.filter(pk=owner.pk).update(is_active=False)
    if identity == "inactive_membership":
        Membership.objects.filter(user=owner, organization=org).update(is_active=False)
    client.force_authenticate(actor)
    expected = 403 if identity == "anonymous" else 404
    assert client.get(list_url(org), {"actor_id": "malformed"}).status_code == expected
    assert client.get(detail_url(org, history[0])).status_code == expected
    assert client.get(reverse("audit-entry", args=[org.pk, uuid.uuid4()])).status_code == expected


@pytest.mark.parametrize(
    "role,expected",
    [
        ("owner", 200),
        ("admin", 200),
        ("auditor", 200),
        ("member", 403),
        ("member_manager", 403),
        ("product_manager", 403),
    ],
)
def test_roles_require_audit_view(client, org, history, member, membership, role, expected):
    membership.role = role
    membership.save()
    client.force_authenticate(member)
    assert client.get(list_url(org)).status_code == expected
    assert client.get(detail_url(org, history[0])).status_code == expected


def test_permission_override_revocation_takes_effect_without_cache(
    client, org, history, owner, member, membership
):
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"audit.view": True},
    )
    client.force_authenticate(member)
    assert client.get(list_url(org)).status_code == 200
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={},
    )
    assert client.get(list_url(org)).status_code == 403
    assert client.get(detail_url(org, history[0])).status_code == 403


def test_cross_tenant_id_actor_and_target_cannot_bypass_scope(
    client, owner, outsider, platform_operator, org, history
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    foreign = AuditEntry.objects.get(organization=other)
    Membership.objects.create(organization=other, user=owner, role="auditor")
    assert client.get(detail_url(other, history[0])).status_code == 404
    assert client.get(detail_url(org, foreign)).status_code == 404
    assert ids(client.get(list_url(other), {"target_id": str(history[0].target_id)})) == []
    assert ids(client.get(list_url(other), {"actor_id": str(owner.pk)})) == []
    assert str(history[0].pk) not in ids(client.get(list_url(other)))


def test_pagination_ties_and_query_cost(client, org, owner, django_assert_num_queries):
    AuditEntry.objects.filter(organization=org).delete()
    now = timezone.now()
    entries = [
        AuditEntry(organization=org, actor=owner, action="organization.created", target_id=org.pk)
        for _ in range(51)
    ]
    AuditEntry.objects.bulk_create(entries)
    AuditEntry.objects.filter(organization=org).update(created_at=now)
    expected = sorted(str(entry.pk) for entry in entries)
    with django_assert_num_queries(4):  # membership + overrides + count + entries, no actor lookups
        first = client.get(list_url(org))
    assert first.data["count"] == 51
    assert ids(first) == expected[:50]
    assert ids(client.get(list_url(org), {"page": 2})) == expected[50:]
    assert ids(client.get(list_url(org), {"page": "last"})) == expected[50:]
    assert client.get(list_url(org), {"page": 3}).status_code == 404
    assert client.get(list_url(org), {"page": "wrong"}).status_code == 404
    with django_assert_num_queries(3):
        assert client.get(detail_url(org, entries[0])).status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_audit_has_no_write_api(client, org, history, method):
    count = AuditEntry.objects.count()
    for url in (list_url(org), detail_url(org, history[0])):
        assert (
            getattr(client, method)(url, {"action": "fake.event"}, format="json").status_code == 405
        )
    assert AuditEntry.objects.count() == count


def test_projection_redacts_legacy_metadata_without_rewriting_database(client, org, owner):
    entry = AuditEntry.objects.create(
        organization=org,
        actor=owner,
        action="membership.access_changed",
        target_id=uuid.uuid4(),
        metadata={
            "user_id": str(owner.pk),
            "role": "member",
            "overrides": {"audit.view": True, "password": "secret"},
            "password": "secret",
            "token": "token-value",
            "request_body": {"secret": "hidden"},
        },
    )
    response = client.get(detail_url(org, entry))
    assert response.data["metadata"] == {"user_id": str(owner.pk), "role": "member"}
    assert (
        "secret" not in response.content.decode() and "token-value" not in response.content.decode()
    )
    entry.refresh_from_db()
    assert entry.metadata["password"] == "secret"  # Read projection, not a cleanup migration.
    AuditEntry.objects.filter(pk=entry.pk).update(action="legacy.unknown")
    assert client.get(detail_url(org, entry)).data["metadata"] == {}


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "unsafe",
        {"password": "secret"},
        {"user_id": "secret"},
        {"role": "secret"},
        {"is_active": "password"},
    ],
)
def test_projection_does_not_trust_arbitrary_nested_legacy_values(payload):
    assert public_metadata(action="membership.changed", payload=payload) == {}


@pytest.mark.parametrize(
    "action,payload",
    [
        ("unknown.action", {}),
        ("organization.created", {"token": "secret"}),
        ("invitation.created", {"user_id": str(uuid.uuid4()), "token": "secret"}),
        ("invitation.created", {"user_id": "secret"}),
        ("membership.changed", {"role": "not-a-role"}),
        ("membership.changed", {"is_active": "false"}),
        ("membership.access_changed", {"overrides": {"password": True}}),
        ("membership.access_changed", {"overrides": {"audit.view": "secret"}}),
        ("entitlement.provisioned", {"seat_limit": True}),
        ("entitlement.provisioned", {"seat_limit": 0}),
        ("entitlement.provisioned", {"starts_at": "2026-11-30"}),
        ("entitlement.provisioned", {"starts_at": "2026-99-99T00:00:00Z"}),
        ("seat.assigned", {"grant_id": 123}),
        ("seat.assigned", []),
    ],
)
def test_writer_rejects_unknown_and_sensitive_metadata_before_persisting(
    org, owner, action, payload
):
    before = (AuditEntry.objects.count(), OutboxEvent.objects.count())
    original_name, original_version = org.name, org.version
    with pytest.raises(ValueError), transaction.atomic():
        locked = Organization.objects.select_for_update().get(pk=org.pk)
        locked.name = "Must roll back"
        locked.save()
        record_change(
            organization=locked, actor=owner, action=action, target_id=org.pk, payload=payload
        )
    org.refresh_from_db()
    assert (org.name, org.version) == (original_name, original_version)
    assert (AuditEntry.objects.count(), OutboxEvent.objects.count()) == before


def test_validated_metadata_is_a_snapshot_not_an_alias():
    payload = {"overrides": {"audit.view": True}}
    validated = validated_metadata(action="membership.access_changed", payload=payload)
    payload["overrides"]["password"] = "secret"
    assert validated == {"overrides": {"audit.view": True}}


def test_real_invitation_audit_and_events_do_not_include_token(owner, org, outsider):
    invitation, token = invite_existing_user(
        actor=owner, organization_id=org.pk, user_id=outsider.pk
    )
    accept_invitation(actor=outsider, token=token)
    audit = json.dumps(
        list(AuditEntry.objects.filter(organization=org).values_list("metadata", flat=True))
    )
    events = json.dumps(
        list(OutboxEvent.objects.filter(organization=org).values_list("payload", flat=True))
    )
    assert token not in audit + events and invitation.token_digest not in audit + events
    assert "token" not in audit + events


def test_audit_failure_rolls_back_domain_outbox_and_version(owner, org, outsider):
    before = (AuditEntry.objects.count(), OutboxEvent.objects.count(), org.version)
    with patch("apps.integrations.services.AuditEntry.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            invite_existing_user(actor=owner, organization_id=org.pk, user_id=outsider.pk)
    from apps.organizations.models import Invitation

    org.refresh_from_db()
    assert not Invitation.objects.exists()
    assert (AuditEntry.objects.count(), OutboxEvent.objects.count(), org.version) == before


def test_audit_admin_is_readonly_and_indexes_are_in_database():
    from django.contrib import admin

    from config.admin import OperationalRecordAdmin

    assert isinstance(admin.site._registry[AuditEntry], OperationalRecordAdmin)
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, AuditEntry._meta.db_table)
    assert {index.name for index in AuditEntry._meta.indexes} <= constraints.keys()


def test_every_current_action_has_a_safe_metadata_contract():
    assert set(METADATA_FIELDS) == {
        "commercial.entitlements_changed",
        "service_identity.organization_bound",
        "notification.created",
        "notice.sent",
        "organization.ownership_transferred",
        "service.manager_changed",
        "notification.batch_sent",
        "notification.read",
        "notification.preference_changed",
        "usage.allocation",
        "usage.reservation",
        "usage.consumption",
        "usage.release",
        "usage.expiration",
        "billing.order_created",
        "billing.order_cancelled",
        "billing.payment_confirmed",
        "billing.payment_verified",
        "entitlement.extended",
        "organization.created",
        "membership.changed",
        "membership.access_changed",
        "invitation.created",
        "invitation.revoked",
        "invitation.accepted",
        "entitlement.provisioned",
        "entitlement.revoked",
        "seat.assigned",
        "seat.released",
    }


@pytest.mark.django_db(transaction=True)
def test_writer_requires_a_business_transaction(org, owner):
    before = AuditEntry.objects.count(), OutboxEvent.objects.count()
    with pytest.raises(RuntimeError, match="transaction"):
        record_change(
            organization=org, actor=owner, action="organization.created", target_id=org.pk
        )
    assert (AuditEntry.objects.count(), OutboxEvent.objects.count()) == before
