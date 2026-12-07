"""Reusable validators for user-uploaded cleanup evidence."""
from django.core.exceptions import ValidationError

MAX_EVIDENCE_IMAGE_SIZE = 5 * 1024 * 1024


def validate_image_size(value):
    if value.size > MAX_EVIDENCE_IMAGE_SIZE:
        raise ValidationError("Evidence images must be 5 MB or smaller.")
