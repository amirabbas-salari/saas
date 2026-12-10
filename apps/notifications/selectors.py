from uuid import UUID

from django.db.models import Case, IntegerField, Value, When
from rest_framework.exceptions import ValidationError

from apps.organizations.selectors import membership_for

from .models import Delivery, Preference
from .policy import MANDATORY_CATEGORIES, Category


def inbox_for(*, user, organization_id):
    membership_for(user=user, organization_id=organization_id)
    return (
        Delivery.objects.filter(
            notification__organization_id=organization_id,
            notification__recipient=user,
            channel=Delivery.Channel.IN_APP,
            status=Delivery.Status.DELIVERED,
        )
        .select_related("notification")
        .annotate(
            _pin_rank=Case(
                When(
                    notification__category=Category.OFFICIAL_NOTICE,
                    read_at__isnull=True,
                    then=Value(1),
                ),
                default=Value(0),
                output_field=IntegerField(),
            )
        )
        .order_by("-_pin_rank", "-created_at", "id")
    )


def filtered_inbox(*, user, organization_id, params):
    queryset = inbox_for(user=user, organization_id=organization_id)
    unknown = set(params) - {"page", "unread", "category", "product_id"}
    if unknown or any(len(params.getlist(key)) != 1 for key in params):
        raise ValidationError(
            {"query": ["Only single-valued page, unread, category and product_id are allowed."]}
        )
    if "unread" in params:
        if params["unread"] not in {"true", "false"}:
            raise ValidationError({"unread": ["Expected true or false."]})
        queryset = queryset.filter(read_at__isnull=params["unread"] == "true")
    if "category" in params:
        if params["category"] not in Category.values:
            raise ValidationError({"category": ["Unknown notification category."]})
        queryset = queryset.filter(notification__category=params["category"])
    if "product_id" in params:
        try:
            product_id = UUID(params["product_id"])
        except (ValueError, TypeError):
            raise ValidationError({"product_id": ["Expected a UUID."]}) from None
        queryset = queryset.filter(notification__product_id=product_id)
    return queryset


def preference_snapshot(*, user, organization_id):
    membership_for(user=user, organization_id=organization_id)
    preference = Preference.objects.filter(user=user, organization_id=organization_id).first()
    return preference_data(preference.activity_enabled if preference else True)


def preference_data(activity_enabled):
    return {
        "activity_enabled": activity_enabled,
        "mandatory_categories": sorted(MANDATORY_CATEGORIES),
        "channel": "in_app",
    }
