"""Cifra el secreto TOTP con la bóveda (fase 4). Reversible: al revertir lo descifra."""

from django.db import migrations, models


def _keyring():  # type: ignore[no-untyped-def]
    from cauce.shared.infrastructure.encryption import get_keyring

    return get_keyring()


def encrypt(apps, schema_editor):  # type: ignore[no-untyped-def]  # noqa: ARG001
    device_model = apps.get_model("identity", "TotpDevice")
    keyring = _keyring()
    for device in device_model.objects.all():
        sealed = keyring.seal(device.secret.encode(), f"totp:{device.user_id}")
        device.secret_ciphertext, device.key_id = sealed.ciphertext, sealed.key_id
        device.save(update_fields=["secret_ciphertext", "key_id"])


def decrypt(apps, schema_editor):  # type: ignore[no-untyped-def]  # noqa: ARG001
    device_model = apps.get_model("identity", "TotpDevice")
    keyring = _keyring()
    for device in device_model.objects.all():
        device.secret = keyring.open(device.secret_ciphertext, f"totp:{device.user_id}").decode()
        device.save(update_fields=["secret"])


class Migration(migrations.Migration):
    dependencies = [("identity", "0001_initial")]

    operations = [
        migrations.AddField(
            "totpdevice", "secret_ciphertext", models.BinaryField(null=True)
        ),
        migrations.AddField(
            "totpdevice", "key_id", models.CharField(max_length=8, default="")
        ),
        migrations.AlterField("totpdevice", "secret", models.CharField(max_length=64, null=True)),
        migrations.RunPython(encrypt, decrypt, elidable=False),
        migrations.RemoveField("totpdevice", "secret"),
        migrations.AlterField("totpdevice", "secret_ciphertext", models.BinaryField()),
        migrations.AlterField("totpdevice", "key_id", models.CharField(max_length=8)),
    ]
