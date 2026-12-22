from django.apps import AppConfig


class TriggersConfig(AppConfig):
    name = "cauce.triggers"
    label = "triggers"
    verbose_name = "Disparadores"

    def ready(self) -> None:
        from cauce.triggers.interface import deps

        deps.register()
