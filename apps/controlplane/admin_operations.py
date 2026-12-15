"""HTML adapters only. Domain services remain the sole business-policy authority."""

from dataclasses import dataclass
from uuid import uuid4

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.billing import payment_services
from apps.billing import services as billing
from apps.catalog.models import Feature, Product
from apps.catalog.services import synchronize_catalog
from apps.entitlements import services as entitlements
from apps.integrations.identities import bind_organization_identity, bind_user_identity
from apps.integrations.service_credentials import revoke_service_credential
from apps.organizations.models import Membership
from apps.organizations.services import change_membership, create_organization
from apps.usage.services import allocate_credits

MAX_INTEGER = 9223372036854775807


class ConfirmedForm(forms.Form):
    confirm = forms.BooleanField(label="اطلاعات، دامنهٔ دسترسی و نتیجهٔ این عملیات را بررسی کردم")


class CatalogForm(ConfirmedForm):
    manifest = forms.JSONField(
        label="مانیفست کاتالوگ (JSON)",
        widget=forms.Textarea(
            attrs={
                "rows": 16,
                "dir": "ltr",
                "spellcheck": "false",
            }
        ),
        help_text='{"products": [{"code": "...", "name": "...", "features": []}]}',
    )


class OrganizationForm(ConfirmedForm):
    name = forms.CharField(label="نام سازمان", max_length=160)
    owner_id = forms.UUIDField(label="شناسهٔ کاربر مالک (UUID)")


class ProductChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.code})"


class FeatureChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.product.code} / {obj.name} ({obj.code})"


class OfferForm(ConfirmedForm):
    product = ProductChoice(label="محصول", queryset=Product.objects.all())
    code = forms.SlugField(label="کد نسخهٔ غیرقابل‌تغییر پلن", max_length=80)
    name = forms.CharField(label="نام پلن", max_length=120)
    amount_irr = forms.IntegerField(
        label="مبلغ ماهانه (ریال؛ نه تومان)", min_value=1, max_value=MAX_INTEGER
    )
    seat_limit = forms.IntegerField(label="ظرفیت تجاری کاربران", min_value=1, max_value=2147483647)
    features = FeatureChoice(
        label="قابلیت‌های همین محصول",
        queryset=Feature.objects.select_related("product").all(),
        widget=forms.SelectMultiple(attrs={"size": 8}),
    )

    def clean(self):
        data = super().clean()
        if data.get("product") and data.get("features"):
            if any(f.product_id != data["product"].pk for f in data["features"]):
                self.add_error("features", "تمام قابلیت‌ها باید متعلق به محصول انتخاب‌شده باشند.")
        return data


class AvailabilityForm(ConfirmedForm):
    offer_id = forms.UUIDField(label="شناسهٔ پلن (UUID)")
    available = forms.TypedChoiceField(
        label="وضعیت انتشار",
        choices=[
            ("yes", "قابل خرید"),
            ("no", "توقف فروش جدید"),
        ],
        coerce=lambda value: value == "yes",
    )


class OrderForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    order_id = forms.UUIDField(label="شناسهٔ سفارش (UUID)")


class VerifyPaymentForm(OrderForm):
    amount_irr = forms.IntegerField(
        label="مبلغ تسویهٔ واقعی (ریال)", min_value=1, max_value=MAX_INTEGER
    )
    settlement_reference = forms.CharField(
        label="مرجع تسویهٔ بررسی‌شده", max_length=160, widget=forms.PasswordInput
    )
    bank_checked = forms.BooleanField(
        label="تسویه را مستقلاً در بانک بررسی کردم؛ این فرم استعلام بانکی انجام نمی‌دهد"
    )


class AllocationForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    product = ProductChoice(label="محصول", queryset=Product.objects.all())
    amount = forms.IntegerField(label="مقدار اعتبار غیرپولی", min_value=1, max_value=MAX_INTEGER)
    reference = forms.CharField(label="مرجع یکتای تخصیص (برای retry ثابت بماند)", max_length=160)


class OrganizationIdentityForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان مرکزی (UUID)")
    product = ProductChoice(label="محصول", queryset=Product.objects.all())
    external_id = forms.CharField(label="شناسهٔ واقعی سازمان در محصول", max_length=160)
    identity_checked = forms.BooleanField(label="مالکیت و صحت این نگاشت را مستقلاً تأیید کردم")


class UserIdentityForm(ConfirmedForm):
    user_id = forms.UUIDField(label="شناسهٔ کاربر مرکزی (UUID)")
    product = ProductChoice(label="محصول", queryset=Product.objects.all())
    external_id = forms.CharField(label="شناسهٔ واقعی کاربر در محصول", max_length=160)
    identity_checked = forms.BooleanField(
        label="اتصال حساب جداگانه تأیید شده؛ تطابق ایمیل کافی نیست"
    )


class RevokeCredentialForm(ConfirmedForm):
    credential_id = forms.UUIDField(label="شناسهٔ credential (نه توکن محرمانه)")


class GrantForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    feature_id = forms.UUIDField(label="شناسهٔ قابلیت (UUID)")
    reference = forms.CharField(label="مرجع غیرمالی یکتا", max_length=160)
    seat_limit = forms.IntegerField(label="ظرفیت تجاری", min_value=1, max_value=2147483647)
    starts_at = forms.DateTimeField(
        label="شروع (UTC)", initial=timezone.now, help_text="نمونه: 2026-12-01 00:00:00+00:00"
    )
    ends_at = forms.DateTimeField(label="پایان (UTC)")


class RevokeGrantForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    grant_id = forms.UUIDField(label="شناسهٔ مجوز تجاری (UUID)")


class MembershipForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    membership_id = forms.UUIDField(label="شناسهٔ عضویت (UUID)")
    role = forms.ChoiceField(
        label="نقش مرکزی؛ نه permission محصول", choices=Membership.Role.choices
    )
    is_active = forms.TypedChoiceField(
        label="وضعیت",
        choices=[
            ("yes", "فعال"),
            ("no", "غیرفعال"),
        ],
        coerce=lambda value: value == "yes",
    )


class DispatchForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="سازمان (خالی برای ارسال سراسری محصول)", required=False)
    product_id = forms.UUIDField(label="محصول (برای ارسال سازمانی عمومی خالی)", required=False)
    idempotency_key = forms.UUIDField(label="کلید عملیات (برای retry تغییر ندهید)", initial=uuid4)
    category = forms.ChoiceField(
        label="نوع",
        choices=[
            ("activity", "اطلاع‌رسانی عادی؛ تابع ترجیحات"),
            ("official_notice", "اعلان رسمی"),
        ],
    )
    title = forms.CharField(label="عنوان", max_length=160)
    body = forms.CharField(label="متن", max_length=4000, widget=forms.Textarea)

    def clean(self):
        data = super().clean()
        if not data.get("organization_id") and not data.get("product_id"):
            raise forms.ValidationError("حداقل سازمان یا محصول را مشخص کنید.")
        return data


@dataclass(frozen=True)
class Operation:
    title: str
    description: str
    form: type[forms.Form]
    permission: str | None
    callback: object

    def allowed(self, user):
        return (
            user.is_active
            and user.is_staff
            and (self.permission is None or user.has_perm(self.permission))
        )

    def run(self, actor, data):
        # Confirmation fields are UI checks; never forwarded as policy inputs.
        data = {
            k: v
            for k, v in data.items()
            if k
            not in {
                "confirm",
                "bank_checked",
                "identity_checked",
            }
        }
        return self.callback(actor, data)


def publish(actor, data):
    product, features = data.pop("product"), data.pop("features")
    return billing.publish_offer(
        actor=actor, product_id=product.pk, feature_ids=[f.pk for f in features], **data
    )


def organization(actor, data):
    from django.shortcuts import get_object_or_404

    return create_organization(
        actor=actor,
        name=data["name"],
        owner=get_object_or_404(get_user_model(), pk=data["owner_id"], is_active=True),
    )


def provision(actor, data):
    from django.shortcuts import get_object_or_404

    feature = get_object_or_404(Feature, pk=data.pop("feature_id"))
    return entitlements.provision_grant_as_operator(actor=actor, feature=feature, **data)


def register_payment(actor, data):
    billing.require_operator(actor)
    return payment_services.reconcile_payment(**data)


def dispatch(actor, data):
    from apps.notifications.dispatches import send_dispatch

    return send_dispatch(actor=actor, **data)


OPERATIONS = {
    "catalog": Operation(
        "همگام‌سازی کاتالوگ",
        "شناسه‌های واقعی محصول را وارد کنید؛ حذف ضمنی نداریم.",
        CatalogForm,
        "catalog.manage_catalog",
        lambda a, d: synchronize_catalog(actor=a, **d),
    ),
    "organization": Operation(
        "ایجاد سازمان",
        "سازمان جدید با مالک فعال؛ بدون انتقال مالکیت موجود.",
        OrganizationForm,
        "accounts.provision_organization",
        organization,
    ),
    "offer": Operation(
        "انتشار نسخهٔ پلن",
        "شرایط پلن تغییرناپذیر است؛ برای تغییر، کد جدید بسازید.",
        OfferForm,
        "billing.manage_billing",
        publish,
    ),
    "availability": Operation(
        "توقف / انتشار فروش پلن",
        "اشتراک موجود تغییر نمی‌کند.",
        AvailabilityForm,
        "billing.manage_billing",
        lambda a, d: billing.set_offer_availability(actor=a, **d),
    ),
    "verify-payment": Operation(
        "ثبت تأیید واقعی پرداخت",
        "فقط پس از بررسی بانکی. رسید ذخیره می‌شود؛ "
        "ثبت اشتراک مرحله‌ای جداست. کلید امضا و نگاشت معتبر لازم است.",
        VerifyPaymentForm,
        "billing.manage_billing",
        lambda a, d: payment_services.verify_manual_payment(actor=a, currency="IRR", **d),
    ),
    "register-payment": Operation(
        "ثبت اشتراک پرداخت تأییدشده",
        "retry امن؛ بدون تأیید بانکی جدید.",
        OrderForm,
        "billing.manage_billing",
        register_payment,
    ),
    "allocate": Operation(
        "تخصیص اعتبار",
        "اعتبار غیرپولی و بدون انقضا؛ مرجع تکراری دوباره نمی‌افزاید.",
        AllocationForm,
        "usage.allocate_credits",
        lambda a, d: allocate_credits(actor=a, product_id=d.pop("product").pk, **d),
    ),
    "bind-organization": Operation(
        "اتصال سازمان به محصول",
        "نگاشت موجود بازنویسی نمی‌شود.",
        OrganizationIdentityForm,
        "integrations.manage_service_identities",
        lambda a, d: bind_organization_identity(actor=a, product_id=d.pop("product").pk, **d),
    ),
    "bind-user": Operation(
        "اتصال تأییدشدهٔ کاربر",
        "این فرم اثبات مالکیت حساب را جایگزین نمی‌کند.",
        UserIdentityForm,
        "integrations.manage_service_identities",
        lambda a, d: bind_user_identity(actor=a, product_id=d.pop("product").pk, **d),
    ),
    "revoke-credential": Operation(
        "ابطال credential",
        "توکن و مجوزهای آن قابل ویرایش نیستند. صدور امن از فرمان موجود انجام می‌شود.",
        RevokeCredentialForm,
        "integrations.manage_service_credentials",
        lambda a, d: revoke_service_credential(actor=a, **d),
    ),
    "grant": Operation(
        "تخصیص مجوز غیرمالی",
        "جایگزین ثبت خرید نیست؛ برای قرارداد غیرمالی مجاز.",
        GrantForm,
        "entitlements.manage_entitlements",
        provision,
    ),
    "revoke-grant": Operation(
        "ابطال مجوز تجاری",
        "ابطال قابلیت؛ بازپرداخت مالی انجام نمی‌دهد.",
        RevokeGrantForm,
        "entitlements.manage_entitlements",
        lambda a, d: entitlements.revoke_grant_as_operator(actor=a, **d),
    ),
    "membership": Operation(
        "تغییر عضویت",
        "فقط با اختیار سازمانی خود شما؛ ادمین مرکزی bypass ندارد. "
        "مالک آخر حفظ می‌شود و عضو غیرفعال با این فرم احیا نمی‌شود.",
        MembershipForm,
        None,
        lambda a, d: change_membership(actor=a, **d),
    ),
    "dispatch": Operation(
        "ارسال اطلاع‌رسانی",
        "فقط با اختیار سازمان/محصول خود شما. "
        "مخاطبان هنگام ارسال تعیین می‌شوند؛ ارسال مالی خودکار نیست.",
        DispatchForm,
        None,
        dispatch,
    ),
}


class AccessForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    membership_id = forms.UUIDField(label="شناسهٔ عضویت (UUID)")
    role = forms.ChoiceField(label="نقش", choices=Membership.Role.choices)
    overrides = forms.JSONField(
        label="تمام overrideها (JSON)",
        initial=dict,
        help_text='نمونه: {"audit.view": true}؛ {} یعنی بدون override',
    )


class InviteEmailForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    email = forms.EmailField(label="ایمیل دریافت‌کننده")


class RevokeInvitationForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    invitation_id = forms.UUIDField(label="شناسهٔ دعوت (UUID)")


class ReplayForm(ConfirmedForm):
    event_id = forms.UUIDField(label="شناسهٔ رویداد ناموفق و منتشرنشده (UUID)")


class TransferPlatformForm(ConfirmedForm):
    user_id = forms.UUIDField(label="شناسهٔ مالک جدید (UUID)")
    current_password = forms.CharField(label="رمز فعلی خودتان", widget=forms.PasswordInput)


class TransferOrganizationForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    membership_id = forms.UUIDField(label="شناسهٔ عضویت مالک جدید (UUID)")
    current_password = forms.CharField(label="رمز فعلی خودتان", widget=forms.PasswordInput)


class ServiceManagerForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="سازمان (برای مدیریت سراسری خالی)", required=False)
    product_id = forms.UUIDField(label="شناسهٔ محصول (UUID)")
    user_id = forms.UUIDField(label="شناسهٔ کاربر (UUID)")
    enabled = forms.TypedChoiceField(
        label="وضعیت مدیریت",
        choices=[
            ("yes", "اعطای اختیار"),
            ("no", "لغو اختیار"),
        ],
        coerce=lambda value: value == "yes",
    )


def access(actor, data):
    from apps.organizations.services import set_membership_access

    return set_membership_access(actor=actor, **data)


def invite_email(actor, data):
    from apps.organizations.invitations import create_invitation

    return create_invitation(actor=actor, delivery="email", **data)


def revoke_invitation(actor, data):
    from apps.organizations.invitations import revoke

    return revoke(actor=actor, **data)


def replay_outbox(actor, data):
    from apps.integrations.services import replay_failed_event
    from config.exceptions import DomainError

    try:
        return replay_failed_event(actor=actor, **data)
    except ValueError:
        raise DomainError(
            "event_not_failed", "Only failed unpublished events may be replayed."
        ) from None


def replay_signal(actor, data):
    from apps.integrations.product_signals import replay_failed_signal

    return replay_failed_signal(actor=actor, event_id=data["event_id"])


def transfer_platform(actor, data):
    from apps.controlplane.services import transfer_platform as transfer

    return transfer(actor=actor, **data)


def transfer_organization(actor, data):
    from apps.controlplane.services import transfer_organization as transfer

    return transfer(actor=actor, **data)


def service_manager(actor, data):
    from apps.controlplane.services import set_service_manager

    return set_service_manager(actor=actor, **data)


OPERATIONS.update(
    {
        "access": Operation(
            "نقش و دسترسی جزئی عضویت",
            "جایگزینی کامل overrideها؛ فقط با اختیار سازمانی.",
            AccessForm,
            None,
            access,
        ),
        "invite-email": Operation(
            "دعوت ایمیلی",
            "صف ارسال ایجاد می‌شود. آدرس عمومی و worker ایمیل لازم است؛ "
            "هیچ توکن دعوتی در پنل نمایش داده نمی‌شود.",
            InviteEmailForm,
            None,
            invite_email,
        ),
        "revoke-invitation": Operation(
            "ابطال دعوت",
            "دعوت پذیرفته‌شده با این عملیات حذف نمی‌شود.",
            RevokeInvitationForm,
            None,
            revoke_invitation,
        ),
        "replay-outbox": Operation(
            "تلاش مجدد رویداد",
            "بدون تغییر شناسه یا بدنه؛ انتشار توسط worker.",
            ReplayForm,
            "integrations.replay_integrations",
            replay_outbox,
        ),
        "replay-signal": Operation(
            "تلاش مجدد سیگنال محصول",
            "فقط سیگنال ناموفق و منتشرنشده.",
            ReplayForm,
            "integrations.replay_integrations",
            replay_signal,
        ),
        "transfer-platform": Operation(
            "انتقال مالکیت پلتفرم",
            "فقط مالک فعلی با رمز خودش؛ superuser به‌تنهایی مالک پلتفرم نیست.",
            TransferPlatformForm,
            None,
            transfer_platform,
        ),
        "transfer-organization": Operation(
            "انتقال مالکیت سازمان",
            "فقط مالک فعلی با رمز خودش؛ عضویت مقصد باید فعال باشد.",
            TransferOrganizationForm,
            None,
            transfer_organization,
        ),
        "service-manager": Operation(
            "تعیین مدیر سرویس",
            "با اختیار مالک پلتفرم یا مالک سازمان؛ بدون ارتقای نقش محلی محصول.",
            ServiceManagerForm,
            None,
            service_manager,
        ),
    }
)


class PaymentVerifierForm(ConfirmedForm):
    organization_id = forms.UUIDField(label="شناسهٔ سازمان (UUID)")
    product_id = forms.UUIDField(label="شناسهٔ محصول (UUID)")
    service_user_id = forms.CharField(label="شناسهٔ واقعی ادمین مالی در محصول", max_length=160)
    enabled = forms.TypedChoiceField(
        label="اختیار تأیید واریز",
        choices=[
            ("yes", "اعطای اختیار مالی"),
            ("no", "لغو اختیار مالی"),
        ],
        coerce=lambda value: value == "yes",
    )


def payment_verifier(actor, data):
    from apps.billing.payment_delegation import set_payment_verifier

    return set_payment_verifier(actor=actor, **data)


OPERATIONS["payment-verifier"] = Operation(
    "تفویض تأیید پرداخت به ادمین محصول",
    "فقط ادمین مالی mapped و عضو فعال؛ scope مالی جداگانه هم لازم است. "
    "لغو اختیار، رسیدهای پرداخت قبلی را حذف نمی‌کند.",
    PaymentVerifierForm,
    "billing.delegate_payment_verification",
    payment_verifier,
)
