"""Real domain workflows on a synthetic product, strictly in local DEBUG databases."""

import json
import os
import re
from datetime import timedelta
from getpass import getpass
from uuid import NAMESPACE_URL, uuid5

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.billing.services import cancel_order, confirm_manual_payment, create_order, publish_offer
from apps.catalog.models import Feature, Product
from apps.catalog.services import synchronize_catalog
from apps.controlplane.models import DemoDataset
from apps.entitlements.services import provision_grant_as_operator
from apps.integrations.identities import bind_organization_identity, bind_user_identity
from apps.notifications.models import Delivery
from apps.notifications.notices import send_notice
from apps.notifications.services import emit_notification, mark_read, update_preferences
from apps.organizations.models import Membership
from apps.organizations.services import (
    accept_invitation,
    change_membership,
    create_organization,
    invite_existing_user,
)
from apps.usage.services import (
    ProductConsumer,
    allocate_credits,
    consume_credits,
    release_credits,
    reserve_credits,
)

# Public, intentionally fixed LOCAL fixture password; never used for existing accounts.
LOCAL_DEMO_ADMIN_PASSWORD = "DemoPass!123"


class Command(BaseCommand):
    help = "Seed local data; select an active superuser or create a demo admin (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--operator",
            help="Existing active superuser (optional; default: select/create a local demo admin)",
        )
        parser.add_argument(
            "--namespace", default="showcase", help="1–24 lowercase ASCII slug chars"
        )

    @sensitive_variables()
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "Demo data is allowed only with DEBUG=True. Use an isolated database."
            )
        namespace = options["namespace"]
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", namespace):
            raise CommandError("Namespace must be 1–24 lowercase ASCII slug characters.")
        self._created_admin_username = None
        try:
            manifest = self.seed(namespace, options["operator"])
        except (IntegrityError, ValidationError) as exc:
            raise CommandError(
                f"Demo creation refused ({type(exc).__name__}); rolled back."
            ) from None
        self.stdout.write(json.dumps(manifest, ensure_ascii=False, indent=2))
        if self._created_admin_username:
            self.stderr.write(
                "LOCAL DEMO ONLY — never use this public password in production.\n"
                f"Admin username: {self._created_admin_username}\n"
                f"Admin password: {LOCAL_DEMO_ADMIN_PASSWORD}\n"
                "Admin URL: /admin/"
            )

    @sensitive_variables()
    @transaction.atomic
    def seed(self, namespace, operator_username=None):
        User = get_user_model()
        eligible = User.objects.select_for_update().filter(
            is_active=True, is_staff=True, is_superuser=True
        )
        if operator_username is not None:
            actor = eligible.filter(username=operator_username).first()
            if actor is None:
                raise CommandError(
                    "--operator must name an existing active staff superuser. "
                    "Omit --operator to select/create a local demo administrator; "
                    "existing accounts are never promoted."
                )
        else:
            actor = eligible.order_by("date_joined", "pk").first()
        existing = DemoDataset.objects.filter(namespace=namespace).first()
        if existing:
            if existing.schema_version != 1:
                raise CommandError("Unsupported seed version; no data changed.")
            for label, ids in existing.manifest["records"].items():
                model = apps.get_model(label)
                if model.objects.filter(pk__in=ids).count() != len(ids):
                    raise CommandError("Demo records are missing. Use a fresh database/namespace.")
            return existing.manifest
        prefix = f"demo-{namespace}"
        roles = ["owner", "owner2", "member", "manager", "auditor", "invitee"]
        usernames = [f"{prefix}-{role}" for role in roles]
        if (
            User.objects.filter(username__in=usernames).exists()
            or Product.objects.filter(code=prefix).exists()
        ):
            raise CommandError("Demo namespace conflicts with existing data; nothing changed.")
        admin_username = f"{prefix}-operator"
        if actor is None and User.objects.filter(username=admin_username).exists():
            raise CommandError(
                "Reserved demo administrator username already exists; no privileges changed. "
                "Choose another --namespace or supply a valid --operator."
            )
        password = os.environ.get("PLATFORM_DEMO_PASSWORD")
        if password is None:
            password = getpass(
                "Password for the six customer demo users (admin password is separate): "
            )
            if password != getpass("Repeat demo password: "):
                raise CommandError("Passwords do not match.")
        if len(password) < 12:
            raise CommandError("Demo password must be at least 12 characters.")
        for name in usernames:
            try:
                validate_password(password, user=User(username=name))
            except ValidationError:
                raise CommandError(
                    "Demo password does not meet configured password policy."
                ) from None
        records = {}

        def track(obj):
            records.setdefault(obj._meta.label, []).append(str(obj.pk))
            return obj

        def key(name):
            return uuid5(NAMESPACE_URL, f"platform-local-demo:{namespace}:{name}")

        admin_created = actor is None
        if admin_created:
            actor = track(
                User.objects.create_superuser(
                    username=admin_username,
                    password=LOCAL_DEMO_ADMIN_PASSWORD,
                    email=f"operator@{prefix}.example.test",
                )
            )

        users = {
            role: track(
                User.objects.create_user(
                    username=f"{prefix}-{role}",
                    password=password,
                    email=f"{role}@{prefix}.example.test",
                    first_name="کاربر دمو",
                    last_name=role,
                )
            )
            for role in roles
        }
        synchronize_catalog(
            actor=actor,
            manifest={
                "products": [
                    {
                        "code": prefix,
                        "name": "محصول نمایشی — بدون اتصال واقعی",
                        "features": [
                            {
                                "code": code,
                                "name": name,
                                "service_feature_id": f"demo.{code}",
                                "description": "دادهٔ ساختگی محلی؛ شناسهٔ واقعی هایفلو نیست.",
                            }
                            for code, name in [("projects", "مدیریت پروژه"), ("reports", "گزارش‌ها")]
                        ],
                    }
                ]
            },
        )
        product = track(Product.objects.get(code=prefix))
        features = [track(f) for f in Feature.objects.filter(product=product).order_by("code")]
        starter = track(
            publish_offer(
                actor=actor,
                product_id=product.pk,
                code=f"{prefix}-starter",
                name="دمو پایه ماهانه",
                amount_irr=1500000,
                seat_limit=5,
                feature_ids=[features[0].pk],
            )
        )
        team = track(
            publish_offer(
                actor=actor,
                product_id=product.pk,
                code=f"{prefix}-team",
                name="دمو تیم ماهانه",
                amount_irr=4500000,
                seat_limit=20,
                feature_ids=[f.pk for f in features],
            )
        )
        active = track(
            create_organization(
                actor=actor, owner=users["owner"], name=f"[DEMO:{namespace}] تیم آفتاب"
            )
        )
        pending = track(
            create_organization(
                actor=actor, owner=users["owner2"], name=f"[DEMO:{namespace}] تیم سپهر"
            )
        )
        expired = track(
            create_organization(
                actor=actor, owner=users["owner2"], name=f"[DEMO:{namespace}] اشتراک منقضی"
            )
        )
        for role in ("member", "manager", "auditor"):
            invitation, token = invite_existing_user(
                actor=users["owner"], organization_id=active.pk, user_id=users[role].pk
            )
            track(invitation)
            membership = accept_invitation(actor=users[role], token=token)
            # The accept use case returns the membership; no raw token is stored in the manifest.
            if role != "member":
                membership = change_membership(
                    actor=users["owner"],
                    organization_id=active.pk,
                    membership_id=membership.pk,
                    role="member_manager" if role == "manager" else "auditor",
                    is_active=True,
                )
        invitation, _ = invite_existing_user(
            actor=users["owner"], organization_id=active.pk, user_id=users["invitee"].pk
        )
        track(invitation)
        for org in (active, pending, expired):
            track(
                bind_organization_identity(
                    actor=actor,
                    organization_id=org.pk,
                    product_id=product.pk,
                    external_id=f"demo:{namespace}:org:{org.pk}",
                )
            )
        for role, user in users.items():
            track(
                bind_user_identity(
                    actor=actor,
                    user_id=user.pk,
                    product_id=product.pk,
                    external_id=f"demo:{namespace}:user:{role}",
                )
            )
        paid_order = track(
            create_order(
                actor=users["owner"],
                organization_id=active.pk,
                offer_id=team.pk,
                idempotency_key=key("paid-order"),
            )
        )
        confirm_manual_payment(
            actor=actor,
            organization_id=active.pk,
            order_id=paid_order.pk,
            settlement_reference=f"DEMO-ONLY:{namespace}:paid",
            amount_irr=team.amount_irr,
            currency="IRR",
        )
        pending_order = track(
            create_order(
                actor=users["owner2"],
                organization_id=pending.pk,
                offer_id=starter.pk,
                idempotency_key=key("pending-order"),
            )
        )
        cancelled_order = track(
            create_order(
                actor=users["owner2"],
                organization_id=pending.pk,
                offer_id=starter.pk,
                idempotency_key=key("cancelled-order"),
            )
        )
        cancel_order(actor=users["owner2"], organization_id=pending.pk, order_id=cancelled_order.pk)
        now = timezone.now()
        track(
            provision_grant_as_operator(
                actor=actor,
                organization_id=expired.pk,
                feature=features[0],
                reference=f"DEMO-ONLY:{namespace}:expired",
                seat_limit=5,
                starts_at=now - timedelta(days=60),
                ends_at=now - timedelta(days=30),
            )
        )
        allocate_credits(
            actor=actor,
            organization_id=active.pk,
            product_id=product.pk,
            amount=10000,
            reference=f"DEMO-ONLY:{namespace}:credits",
        )
        consumer = ProductConsumer(product.pk)
        for state, amount in (("held", 300), ("consumed", 500), ("released", 200)):
            reservation = track(
                reserve_credits(
                    consumer=consumer,
                    organization_id=active.pk,
                    amount=amount,
                    idempotency_key=key(f"reservation:{state}"),
                    expires_at=now + timedelta(days=1),
                )
            )
            if state == "consumed":
                consume_credits(
                    consumer=consumer,
                    organization_id=active.pk,
                    reservation_id=reservation.pk,
                    amount=350,
                )
            elif state == "released":
                release_credits(
                    consumer=consumer, organization_id=active.pk, reservation_id=reservation.pk
                )
        notice = send_notice(
            actor=users["owner"],
            organization_id=active.pk,
            idempotency_key=key("notice"),
            title="به محیط نمایشی خوش آمدید",
            body="این اعلان و تمام اطلاعات این تیم ساختگی است.",
        )
        track(notice)
        delivery = Delivery.objects.get(
            notification__notice=notice, notification__recipient=users["member"]
        )
        mark_read(actor=users["member"], organization_id=active.pk, delivery_id=delivery.pk)
        update_preferences(
            actor=users["auditor"], organization_id=active.pk, activity_enabled=False
        )
        emit_notification(
            organization_id=active.pk,
            recipient_id=users["auditor"].pk,
            idempotency_key=key("suppressed"),
            source="demo.seed",
            category="activity",
            title="نمونهٔ اعلان اختیاری",
            body="این مورد با ترجیح کاربر suppress می‌شود.",
        )
        emit_notification(
            organization_id=active.pk,
            recipient_id=users["member"].pk,
            idempotency_key=key("activity"),
            source="demo.seed",
            category="activity",
            title="پروژهٔ نمایشی آماده است",
            body="هیچ درخواست واقعی به هایفلو ارسال نشده است.",
        )
        # Track service-generated core rows, too, so a partial deletion is not silently repaired.
        for membership in Membership.objects.filter(organization__in=[active, pending, expired]):
            track(membership)
        from apps.billing.models import Subscription
        from apps.usage.models import Wallet

        for obj in Subscription.objects.filter(organization=active):
            track(obj)
        for obj in Wallet.objects.filter(organization=active):
            track(obj)
        manifest = {
            "schema_version": 1,
            "namespace": namespace,
            "synthetic_only": True,
            "product_code": prefix,
            "admin_url": "/admin/",
            "operator": {
                "username": actor.username,
                "id": str(actor.pk),
                "created_by_seed": admin_created,
            },
            "api_docs_url": "/api/docs/",
            "users": {
                role: {"username": u.username, "id": str(u.pk), "staff": False}
                for role, u in users.items()
            },
            "organizations": {
                "active": str(active.pk),
                "pending": str(pending.pk),
                "expired": str(expired.pk),
            },
            "orders": {
                "paid_demo_no_signed_proof": str(paid_order.pk),
                "pending": str(pending_order.pk),
                "cancelled": str(cancelled_order.pk),
            },
            "notes": [
                "No real HiFlow connection, credentials, signing keys or bank settlement.",
                "Use the reported operator for admin; the six customer demo users are not staff.",
                "Rerun returns this manifest without resetting passwords or duplicating data.",
            ],
            "records": records,
        }
        DemoDataset.objects.create(namespace=namespace, created_by=actor, manifest=manifest)
        if admin_created:
            self._created_admin_username = actor.username
        return manifest
