from django.db import migrations, models


def forward(apps, schema_editor):
    apps.get_model("organizations", "MembershipPermission").objects.using(schema_editor.connection.alias).filter(code="seats.view").update(code="entitlements.view")


def backward(apps, schema_editor):
    apps.get_model("organizations", "MembershipPermission").objects.using(schema_editor.connection.alias).filter(code="entitlements.view").update(code="seats.view")


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0004_organizationcreation'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='membershippermission',
            name='known_platform_permission',
        ),
        migrations.AlterField(
            model_name='membershippermission',
            name='code',
            field=models.CharField(choices=[('members.view', 'View organization members'), ('members.invite', 'Invite existing users'), ('members.manage', 'Suspend ordinary members'), ('access.manage', 'Manage roles and permission overrides'), ('sections.view', 'View organization product sections'), ('entitlements.view', 'View organization commercial entitlements'), ('seats.manage', 'Retired legacy permission (no effect)'), ('audit.view', 'View organization audit history')], max_length=32),
        ),
        migrations.RunPython(forward, backward),
        migrations.AddConstraint(
            model_name='membershippermission',
            constraint=models.CheckConstraint(condition=models.Q(('code__in', ['members.view', 'members.invite', 'members.manage', 'access.manage', 'sections.view', 'entitlements.view', 'seats.manage', 'audit.view'])), name='known_platform_permission'),
        ),
    ]
