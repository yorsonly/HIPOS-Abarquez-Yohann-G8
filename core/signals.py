"""Keep physical photo evidence in sync with database deletion."""
import logging

from django.db import transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import PhotoEvidence

logger = logging.getLogger(__name__)


@receiver(pre_delete, sender=PhotoEvidence)
def remove_photo_file_after_commit(sender, instance, **kwargs):
    """Delete an uploaded image only after the database deletion commits.

    ``pre_delete`` also fires when PhotoEvidence is removed by a cascading
    deletion (for example, deleting its parent CleanupSubmission).
    """
    if not instance.image or not instance.image.name:
        return

    storage = instance.image.storage
    name = instance.image.name

    def delete_file():
        try:
            storage.delete(name)
        except Exception:  # pragma: no cover - depends on external storage failure
            logger.exception("Could not remove deleted HIPOS evidence file %s", name)

    transaction.on_commit(delete_file)
