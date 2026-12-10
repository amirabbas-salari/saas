from django.db import migrations, models


def drop_notice_overrides_on_reverse(apps, schema_editor):
    # The previous DB constraint cannot represent this new permission. Back up before rollback.
    apps.get_model("organizations", "MembershipPermission").objects.using(
        schema_editor.connection.alias
    ).filter(code="notices.send").delete()


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0006_invitation_onboarding'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='membershippermission',
            name='known_platform_permission',
        ),
        migrations.AlterField(
            model_name='membershippermission',
            name='code',
            field=models.CharField(choices=[('members.view', 'View organization members'), ('members.invite', 'Invite existing users'), ('members.manage', 'Suspend ordinary members'), ('access.manage', 'Manage roles and permission overrides'), ('sections.view', 'View organization product sections'), ('entitlements.view', 'View organization commercial entitlements'), ('seats.manage', 'Retired legacy permission (no effect)'), ('notices.send', 'Send official notices and view their read receipts'), ('audit.view', 'View organization audit history')], max_length=32),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_notice_overrides_on_reverse),
        migrations.AddConstraint(
            model_name='membershippermission',
            constraint=models.CheckConstraint(condition=models.Q(('code__in', ['members.view', 'members.invite', 'members.manage', 'access.manage', 'sections.view', 'entitlements.view', 'seats.manage', 'notices.send', 'audit.view'])), name='known_platform_permission'),
        ),
    ]
