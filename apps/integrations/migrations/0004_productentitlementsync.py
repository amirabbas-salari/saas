import django.db.models.deletion
import uuid
from django.db import migrations, models


def seed_pending(apps, schema_editor):
    Grant = apps.get_model("entitlements", "FeatureGrant")
    State = apps.get_model("integrations", "ProductEntitlementSync")
    alias = schema_editor.connection.alias
    pairs = Grant.objects.using(alias).order_by().values_list("organization_id", "feature__product_id").distinct()
    for organization_id, product_id in pairs.iterator():
        State.objects.using(alias).get_or_create(organization_id=organization_id, product_id=product_id, defaults={"revision": 1})


class Migration(migrations.Migration):

    dependencies = [
        ("entitlements", "0002_alter_featuregrant_options"),
        ('catalog', '0003_feature_description_feature_service_feature_id_and_more'),
        ('integrations', '0003_organizationserviceidentity_userserviceidentity'),
        ('organizations', '0005_remove_membershippermission_known_platform_permission_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProductEntitlementSync',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('revision', models.PositiveBigIntegerField(default=0)),
                ('applied_revision', models.PositiveBigIntegerField(default=0)),
                ('exported_revision', models.PositiveBigIntegerField(default=0)),
                ('exported_digest', models.CharField(blank=True, default='', max_length=64)),
                ('acknowledged_at', models.DateTimeField(null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('organization', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='organizations.organization')),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='catalog.product')),
            ],
            options={
                'ordering': ['product_id', 'id'],
                'constraints': [models.UniqueConstraint(fields=('organization', 'product'), name='product_entitlement_sync_unique'), models.CheckConstraint(condition=models.Q(('applied_revision__lte', models.F('revision'))), name='sync_applied_not_ahead'), models.CheckConstraint(condition=models.Q(('exported_revision__lte', models.F('revision'))), name='sync_export_not_ahead')],
            },
        ),
        migrations.RunPython(seed_pending, migrations.RunPython.noop),
    ]
