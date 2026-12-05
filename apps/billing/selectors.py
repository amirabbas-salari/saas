from django.db.models import Exists, OuterRef

from .models import Order, Subscription, SubscriptionGrant
from .services import require_owner


def orders_for(*, user, organization_id):
    require_owner(user=user, organization_id=organization_id)
    return (
        Order.objects.filter(organization_id=organization_id)
        .select_related("offer")
        .prefetch_related("offer__features")
    )


def subscriptions_for(*, user, organization_id):
    require_owner(user=user, organization_id=organization_id)
    return Subscription.objects.filter(organization_id=organization_id).annotate(
        has_revoked=Exists(
            SubscriptionGrant.objects.filter(
                subscription_id=OuterRef("pk"), grant__revoked_at__isnull=False
            )
        )
    )
