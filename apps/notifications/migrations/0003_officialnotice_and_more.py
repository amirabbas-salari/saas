import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0002_notification_notification_recipient_inbox'),
        ('organizations', '0007_remove_membershippermission_known_platform_permission_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='OfficialNotice',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('idempotency_key', models.UUIDField()),
                ('title', models.CharField(max_length=160)),
                ('body', models.TextField(max_length=4000)),
                ('audience', models.CharField(choices=[('all', 'All active members at send time'), ('selected', 'Selected active members')], max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['-created_at', 'id'],
            },
        ),
        migrations.RemoveConstraint(
            model_name='notification',
            name='notification_known_category',
        ),
        migrations.AlterField(
            model_name='notification',
            name='category',
            field=models.CharField(choices=[('official_notice', 'Required high-priority official notice'), ('activity', 'Optional activity'), ('administrative', 'Required administrative notice')], max_length=24),
        ),
        migrations.AddField(
            model_name='officialnotice',
            name='organization',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='organizations.organization'),
        ),
        migrations.AddField(
            model_name='officialnotice',
            name='sender',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='notification',
            name='notice',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='notifications.officialnotice'),
        ),
        migrations.AddConstraint(
            model_name='notification',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('category', 'official_notice'), ('notice__isnull', False)), models.Q(models.Q(('category', 'official_notice'), _negated=True), ('notice__isnull', True)), _connector='OR'), name='notification_official_notice_link'),
        ),
        migrations.AddConstraint(
            model_name='notification',
            constraint=models.UniqueConstraint(fields=('notice', 'recipient'), name='notice_unique_recipient'),
        ),
        migrations.AddConstraint(
            model_name='notification',
            constraint=models.CheckConstraint(condition=models.Q(('category__in', ['official_notice', 'activity', 'administrative'])), name='notification_known_category'),
        ),
        migrations.AddConstraint(
            model_name='officialnotice',
            constraint=models.UniqueConstraint(fields=('organization', 'idempotency_key'), name='official_notice_org_key'),
        ),
    ]
