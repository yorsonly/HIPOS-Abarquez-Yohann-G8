"""Create repeatable demo accounts and data for a deployed HIPOS evaluation."""

import os
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.models import UserProfile
from core.models import (
    AreaAssignment,
    CleanupArea,
    CleanupSubmission,
    Event,
    PhotoEvidence,
    WasteCategory,
    WasteRecord,
)


User = get_user_model()


class Command(BaseCommand):
    help = "Create demo test accounts and sample cleanup data; safe to rerun."

    def _ensure_user(self, *, username, email, first_name, last_name, role, password_env):
        password = os.getenv(password_env, "").strip()
        if not password:
            raise CommandError(
                f"Set {password_env} in the hosting environment before seeding demo data."
            )

        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": email,
                "first_name": first_name,
                "last_name": last_name,
                "is_active": True,
            },
        )
        if not created and user.email.strip().lower() != email.lower():
            raise CommandError(
                f"The username {username!r} already exists with a different email; "
                "refusing to modify that account."
            )

        user.email = email
        user.first_name = first_name
        user.last_name = last_name
        user.is_active = True
        # These are demo-only accounts. Reassert their documented test passwords
        # at each seed run so the published evaluation credentials remain usable.
        user.set_password(password)
        user.save()

        profile, _ = UserProfile.objects.get_or_create(
            user=user,
            defaults={"role": role},
        )
        if profile.role != role:
            profile.role = role
            profile.save(update_fields=["role", "updated_at"])
        return user

    @staticmethod
    def _demo_photo():
        image = Image.new("RGB", (760, 420), "#ECE7DF")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((28, 28, 732, 392), radius=24, fill="#FFFFFF", outline="#DED8D0", width=4)
        draw.text((64, 105), "HIPOS DEMO EVIDENCE", fill="#433C49")
        draw.text((64, 160), "Generated placeholder image", fill="#2D2A35")
        draw.text((64, 205), "Not a photograph of an actual cleanup.", fill="#68636D")
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return ContentFile(buffer.getvalue(), name="hipos-demo-evidence.png")

    @transaction.atomic
    def handle(self, *args, **options):
        organizer = self._ensure_user(
            username="demo-organizer",
            email="demo-organizer@example.com",
            first_name="Demo",
            last_name="Organizer",
            role=UserProfile.Role.ORGANIZER,
            password_env="HIPOS_DEMO_ORGANIZER_PASSWORD",
        )
        member = self._ensure_user(
            username="demo-member",
            email="demo-member@example.com",
            first_name="Demo",
            last_name="Member",
            role=UserProfile.Role.CLEANUP_MEMBER,
            password_env="HIPOS_DEMO_MEMBER_PASSWORD",
        )
        self._ensure_user(
            username="demo-reviewer",
            email="demo-reviewer@example.com",
            first_name="Demo",
            last_name="Reviewer",
            role=UserProfile.Role.REVIEWER,
            password_env="HIPOS_DEMO_REVIEWER_PASSWORD",
        )

        event, created = Event.objects.get_or_create(
            title="HIPOS Deployment Demonstration",
            created_by=organizer,
            defaults={
                "event_date": timezone.localdate() + timedelta(days=30),
                "venue": "Campus Demonstration Area",
                "details": "Sample event created for the HIPOS PD4 deployment evaluation.",
                "status": Event.Status.OPEN,
            },
        )
        if not created:
            event.event_date = timezone.localdate() + timedelta(days=30)
            event.venue = "Campus Demonstration Area"
            event.details = "Sample event created for the HIPOS PD4 deployment evaluation."
            event.status = Event.Status.OPEN
            event.save(update_fields=["event_date", "venue", "details", "status", "updated_at"])

        in_progress_area, _ = CleanupArea.objects.get_or_create(
            event=event,
            name="Main Hall",
            defaults={
                "description": "Demo area for editing notes, recording waste, and uploading evidence.",
                "location_notes": "Main Hall",
            },
        )
        review_area, _ = CleanupArea.objects.get_or_create(
            event=event,
            name="East Courtyard",
            defaults={
                "description": "Demo area with a sample submission waiting for reviewer action.",
                "location_notes": "East Courtyard",
            },
        )

        for area in (in_progress_area, review_area):
            AreaAssignment.objects.get_or_create(
                area=area,
                member=member,
                defaults={"assigned_by": organizer},
            )

        now = timezone.now()
        in_progress_submission, _ = CleanupSubmission.objects.get_or_create(
            area=in_progress_area,
            member=member,
            defaults={
                "status": CleanupSubmission.Status.IN_PROGRESS,
                "notes": "Demo in-progress cleanup. Add a photo and submit it for review.",
                "started_at": now,
            },
        )
        submitted_submission, _ = CleanupSubmission.objects.get_or_create(
            area=review_area,
            member=member,
            defaults={
                "status": CleanupSubmission.Status.SUBMITTED,
                "notes": "Demo cleanup record prepared for reviewer verification.",
                "started_at": now,
                "submitted_at": now,
            },
        )

        plastic, _ = WasteCategory.objects.get_or_create(
            name="Plastic",
            defaults={"description": "Plastic bottles, cups, wrappers, and containers."},
        )
        biodegradable, _ = WasteCategory.objects.get_or_create(
            name="Biodegradable",
            defaults={"description": "Food scraps, leaves, and other compostable waste."},
        )
        WasteRecord.objects.get_or_create(
            submission=in_progress_submission,
            category=plastic,
            defaults={
                "estimated_quantity": Decimal("2.00"),
                "unit": WasteRecord.Unit.BAGS,
                "notes": "Sample estimated quantity for the in-progress demo.",
            },
        )
        WasteRecord.objects.get_or_create(
            submission=submitted_submission,
            category=biodegradable,
            defaults={
                "estimated_quantity": Decimal("1.50"),
                "unit": WasteRecord.Unit.KILOGRAMS,
                "notes": "Sample estimated quantity for reviewer demonstration.",
            },
        )

        if not submitted_submission.photos.exists():
            photo = PhotoEvidence(
                submission=submitted_submission,
                caption="Generated demo placeholder; not actual cleanup evidence.",
                uploaded_by=member,
            )
            photo.image.save("hipos-demo-evidence.png", self._demo_photo(), save=True)

        self.stdout.write(
            self.style.SUCCESS(
                "HIPOS demo accounts and sample data are ready. "
                "The demo photo is a clearly labelled generated placeholder."
            )
        )
        self.stdout.write("Organizer username: demo-organizer")
        self.stdout.write("Cleanup Member username: demo-member")
        self.stdout.write("Reviewer username: demo-reviewer")
