import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0005_remove_membershippermission_known_platform_permission_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='InvitationMail',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(choices=[('queued', 'Queued'), ('sent', 'Accepted by mail backend'), ('failed', 'Failed'), ('cancelled', 'Cancelled')], default='queued', max_length=12)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('next_attempt_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('last_error', models.CharField(blank=True, default='', max_length=80)),
            ],
        ),
        migrations.CreateModel(
            name='VerifiedInvitationEmail',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(max_length=254, unique=True)),
                ('verified_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.AddField(
            model_name='invitation',
            name='invited_email',
            field=models.EmailField(blank=True, default='', max_length=254),
        ),
        migrations.AddField(
            model_name='invitation',
            name='kind',
            field=models.CharField(choices=[('user', 'Existing user'), ('link', 'Transferable link'), ('email', 'Email recipient')], default='user', max_length=8),
        ),
        migrations.AlterField(
            model_name='invitation',
            name='invited_user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='invitation',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('invited_email', ''), ('invited_user__isnull', False), ('kind', 'user')), models.Q(('invited_email', ''), ('invited_user__isnull', True), ('kind', 'link')), models.Q(('kind', 'email'), models.Q(('invited_email', ''), _negated=True)), _connector='OR'), name='invitation_target_shape'),
        ),
        migrations.AddConstraint(
            model_name='invitation',
            constraint=models.UniqueConstraint(condition=models.Q(('accepted_at', None), ('kind', 'email'), ('revoked_at', None)), fields=('organization', 'invited_email'), name='unique_pending_email_invitation'),
        ),
        migrations.AddField(
            model_name='invitationmail',
            name='invitation',
            field=models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to='organizations.invitation'),
        ),
        migrations.AddField(
            model_name='verifiedinvitationemail',
            name='user',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddIndex(
            model_name='invitationmail',
            index=models.Index(fields=['status', 'next_attempt_at', 'id'], name='invitation_mail_due_idx'),
        ),
    ]
