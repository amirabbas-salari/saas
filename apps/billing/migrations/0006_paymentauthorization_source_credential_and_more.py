import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0005_paymentauthorization_applied_revision'),
        ('catalog', '0003_feature_description_feature_service_feature_id_and_more'),
        ('integrations', '0007_productsignal_productsignalreplay_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='paymentauthorization',
            name='source_credential',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='integrations.servicecredential'),
        ),
        migrations.AddField(
            model_name='paymentauthorization',
            name='source_service_user_id',
            field=models.CharField(blank=True, default='', max_length=160),
        ),
        migrations.CreateModel(
            name='PaymentVerifierGrant',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_active', models.BooleanField(default=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('granted_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('mapping', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='integrations.organizationserviceidentity')),
                ('service_user', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='integrations.userserviceidentity')),
            ],
            options={
                'permissions': [('delegate_payment_verification', 'Can delegate manual settlement verification')],
            },
        ),
        migrations.CreateModel(
            name='PaymentVerificationSubmission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('verification_id', models.UUIDField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('credential', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='integrations.servicecredential')),
                ('order', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='billing.order')),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='catalog.product')),
                ('verifier', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='billing.paymentverifiergrant')),
            ],
        ),
        migrations.CreateModel(
            name='PaymentVerifierGrantEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('enabled', models.BooleanField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('grant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='billing.paymentverifiergrant')),
            ],
        ),
        migrations.AddConstraint(
            model_name='paymentverifiergrant',
            constraint=models.UniqueConstraint(fields=('mapping', 'service_user'), name='billing_unique_payment_verifier'),
        ),
        migrations.AddConstraint(
            model_name='paymentverificationsubmission',
            constraint=models.UniqueConstraint(fields=('product', 'verification_id'), name='billing_verification_request_key'),
        ),
    ]
