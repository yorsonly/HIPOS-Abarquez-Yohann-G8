from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Events and cleanup"

    def ready(self):
        # Register file cleanup for PhotoEvidence, including cascade deletes.
        from . import signals  # noqa: F401
