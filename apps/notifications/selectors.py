from rest_framework.exceptions import ValidationError

from apps.organizations.selectors import membership_for

from .models import Delivery, Preference
from .policy import MANDATORY_CATEGORIES


def inbox_for(*, user, organization_id):
    membership_for(user=user, organization_id=organization_id)
    return Delivery.objects.filter(
        notification__organization_id=organization_id,
        notification__recipient=user,
        channel=Delivery.Channel.IN_APP,
        status=Delivery.Status.DELIVERED,
    ).select_related("notification")


def filtered_inbox(*, user, organization_id, params):
    queryset = inbox_for(user=user, organization_id=organization_id)
    unknown = set(params) - {"page", "unread"}
    if unknown or any(len(params.getlist(key)) != 1 for key in params):
        raise ValidationError({"query": ["Only single-valued page and unread are allowed."]})
    if "unread" in params:
        if params["unread"] not in {"true", "false"}:
            raise ValidationError({"unread": ["Expected true or false."]})
        queryset = queryset.filter(read_at__isnull=params["unread"] == "true")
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
