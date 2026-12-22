from django.apps import AppConfig


class DemoConfig(AppConfig):
    name = "cauce.demo"
    label = "demo"
    verbose_name = "Demostración"

    def ready(self) -> None:
        from django.utils import timezone

        from cauce.demo.application.demo import purge_expired
        from cauce.engine.api import every_minute

        # Siempre, aunque la demo se apague: lo que ya se creó también debe vencer.
        every_minute("demo", lambda: purge_expired(timezone.now()))
