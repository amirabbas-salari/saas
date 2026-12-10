import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0003_feature_description_feature_service_feature_id_and_more'),
        ('notifications', '0003_officialnotice_and_more'),
        ('organizations', '0008_remove_membershippermission_known_platform_permission_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='notification',
            name='product',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='catalog.product'),
        ),
        migrations.CreateModel(
            name='NotificationDispatch',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('idempotency_key', models.UUIDField()),
                ('category', models.CharField(choices=[('activity', 'Ordinary'), ('official_notice', 'Official')], max_length=24)),
                ('title', models.CharField(max_length=160)),
                ('body', models.TextField(max_length=4000)),
                ('selected_recipients', models.JSONField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('organization', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='organizations.organization')),
                ('product', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='catalog.product')),
                ('sender', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_at', 'id'],
            },
        ),
        migrations.AddField(
            model_name='notification',
            name='dispatch',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to='notifications.notificationdispatch'),
        ),
        migrations.AddConstraint(
            model_name='notificationdispatch',
            constraint=models.CheckConstraint(condition=models.Q(('organization__isnull', False), ('product__isnull', False), _connector='OR'), name='dispatch_has_scope'),
        ),
        migrations.AddConstraint(
            model_name='notificationdispatch',
            constraint=models.CheckConstraint(condition=models.Q(('category__in', ['activity', 'official_notice'])), name='dispatch_known_category'),
        ),
        migrations.AddConstraint(
            model_name='notificationdispatch',
            constraint=models.UniqueConstraint(condition=models.Q(('product', None)), fields=('organization', 'idempotency_key'), name='dispatch_org_key'),
        ),
        migrations.AddConstraint(
            model_name='notificationdispatch',
            constraint=models.UniqueConstraint(condition=models.Q(('organization__isnull', False)), fields=('product', 'organization', 'idempotency_key'), name='dispatch_org_product_key'),
        ),
        migrations.AddConstraint(
            model_name='notificationdispatch',
            constraint=models.UniqueConstraint(condition=models.Q(('organization', None)), fields=('product', 'idempotency_key'), name='dispatch_global_product_key'),
        ),
    ]
