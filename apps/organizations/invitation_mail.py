"""Explicit mail worker; 'sent' means mail backend accepted it, not inbox delivery."""

import hashlib
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from .invitations import email_token, invitation_url
from .models import InvitationMail, Organization


@transaction.atomic
@sensitive_variables()
def send_one(mail_id):
    # Same lock order as all invitation writers. Timeout bounds the network operation.
    candidate = InvitationMail.objects.select_related("invitation").get(pk=mail_id)
    Organization.objects.select_for_update().get(pk=candidate.invitation.organization_id)
    mail = InvitationMail.objects.select_for_update().select_related("invitation").get(pk=mail_id)
    invitation = mail.invitation
    now = timezone.now()
    if mail.status != "queued" or mail.next_attempt_at > now:
        return False
    if invitation.accepted_at or invitation.revoked_at or invitation.expires_at <= now:
        mail.status = "cancelled"
        mail.save(update_fields=["status"])
        return False
    mail.attempts += 1
    try:
        token = email_token(invitation)
        if not constant_time_compare(
            hashlib.sha256(token.encode()).hexdigest(), invitation.token_digest
        ):
            raise ValueError("Email token key changed; issue a new invitation.")
        url = invitation_url(token, email=True)
        message = EmailMessage(
            subject="دعوت به عضویت در سازمان",
            body=(
                "برای ورود یا ساخت حساب و پذیرش دعوت، لینک زیر را باز کنید. "
                "این دعوت یک‌بارمصرف است و هفت روز اعتبار دارد.\n\n"
                + url
                + "\n\nاگر انتظار این دعوت را ندارید، آن را نادیده بگیرید."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[invitation.invited_email],
        )
        if message.send(fail_silently=False) != 1:
            raise RuntimeError("Mail backend did not accept message")
    except Exception as exc:
        # Never persist exception text (can contain credentials, recipient, or full link).
        mail.last_error = type(exc).__name__[:80]
        mail.status = (
            "failed" if mail.attempts >= settings.INVITATION_EMAIL_MAX_ATTEMPTS else "queued"
        )
        mail.next_attempt_at = now + timedelta(seconds=min(3600, 60 * 2 ** min(mail.attempts, 6)))
    else:
        mail.status, mail.sent_at, mail.last_error = "sent", now, ""
    mail.save(update_fields=["attempts", "status", "sent_at", "last_error", "next_attempt_at"])
    return mail.status == "sent"
