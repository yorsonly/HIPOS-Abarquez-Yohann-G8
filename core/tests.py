from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import os
import tempfile

from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import UserProfile
from .forms import ReviewForm
from config.views import custom_500
from .models import AreaAssignment, CleanupArea, CleanupSubmission, Event
from .models import PhotoEvidence, Review, WasteCategory, WasteRecord


def test_image_upload(filename="cleanup.jpg", color="green"):
    image_buffer = BytesIO()
    Image.new("RGB", (20, 20), color=color).save(image_buffer, format="JPEG")
    image_buffer.seek(0)
    return SimpleUploadedFile(
        filename,
        image_buffer.read(),
        content_type="image/jpeg",
    )


class RoleAccessTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user(username="member", email="member@example.com", password="SafePass!2026")
        UserProfile.objects.create(user=self.member, role=UserProfile.Role.CLEANUP_MEMBER)
        self.organizer = User.objects.create_user(username="organizer", email="organizer@example.com", password="SafePass!2026")
        UserProfile.objects.create(user=self.organizer, role=UserProfile.Role.ORGANIZER)

    def test_member_cannot_open_organizer_dashboard(self):
        self.client.login(username="member", password="SafePass!2026")
        response = self.client.get(reverse("organizer_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard"))

    def test_organizer_can_create_event(self):
        self.client.login(username="organizer", password="SafePass!2026")
        response = self.client.post(reverse("event_create"), {
            "title": "Campus Forum", "event_date": (date.today() + timedelta(days=5)).isoformat(),
            "venue": "Gymnasium", "details": "Post-event cleanup test", "status": "open",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Event.objects.filter(title="Campus Forum", created_by=self.organizer).exists())


class SubmissionDeletionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner",
            email="owner@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.owner, role=UserProfile.Role.CLEANUP_MEMBER)
        self.other_member = User.objects.create_user(
            username="other-member",
            email="other@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.other_member, role=UserProfile.Role.CLEANUP_MEMBER)
        self.organizer = User.objects.create_user(
            username="submission-organizer",
            email="submission-organizer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.organizer, role=UserProfile.Role.ORGANIZER)

        self.event = Event.objects.create(
            title="Cleanup Event",
            event_date=date.today() + timedelta(days=5),
            venue="Library",
            details="Test cleanup",
            status=Event.Status.OPEN,
            created_by=self.organizer,
        )
        self.area = CleanupArea.objects.create(
            event=self.event,
            name="West Wing",
            description="Test area",
        )
        AreaAssignment.objects.create(area=self.area, member=self.owner, assigned_by=self.organizer)
        AreaAssignment.objects.create(area=self.area, member=self.other_member, assigned_by=self.organizer)

    def create_submission(self, status, member=None):
        return CleanupSubmission.objects.create(
            area=self.area,
            member=member or self.owner,
            status=status,
        )

    def login_owner(self):
        self.client.login(username="owner", password="SafePass!2026")

    def test_owner_can_delete_in_progress_submission_by_post(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("area_detail", args=[self.area.pk]))
        self.assertFalse(CleanupSubmission.objects.filter(pk=submission.pk).exists())
        messages = list(response.wsgi_request._messages)
        self.assertTrue(any("deleted" in str(message).lower() for message in messages))

    def test_member_cannot_delete_another_members_submission(self):
        submission = self.create_submission(
            CleanupSubmission.Status.IN_PROGRESS,
            member=self.other_member,
        )
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("member_dashboard"))
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())
        messages = list(response.wsgi_request._messages)
        self.assertTrue(any("could not be deleted" in str(message).lower() for message in messages))

    def test_member_cannot_delete_submitted_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.SUBMITTED)
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("submission_detail", args=[submission.pk]))
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_member_cannot_delete_pending_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.PENDING)
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("submission_detail", args=[submission.pk]))
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_member_cannot_delete_completed_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.COMPLETED)
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("submission_detail", args=[submission.pk]))
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_member_cannot_delete_needs_cleanup_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.NEEDS_CLEANUP)
        self.login_owner()

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("submission_detail", args=[submission.pk]))
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_get_cannot_delete_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        self.login_owner()

        response = self.client.get(reverse("delete_submission", args=[submission.pk]))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_delete_requires_csrf_token(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)

        response = csrf_client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertEqual(response.status_code, 403)
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_put_cannot_delete_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        self.login_owner()

        response = self.client.put(reverse("delete_submission", args=[submission.pk]))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_non_member_role_cannot_delete_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        self.client.login(username="submission-organizer", password="SafePass!2026")

        response = self.client.post(reverse("delete_submission", args=[submission.pk]))

        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertTrue(CleanupSubmission.objects.filter(pk=submission.pk).exists())

    def test_owner_sees_delete_action_for_in_progress_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.IN_PROGRESS)
        self.login_owner()

        response = self.client.get(reverse("submission_detail", args=[submission.pk]))

        self.assertEqual(response.status_code, 200)
        delete_url = reverse("delete_submission", args=[submission.pk])
        self.assertContains(response, delete_url)
        self.assertContains(response, "Delete submission")
        self.assertContains(response, "return confirm(")

    def test_owner_does_not_see_delete_action_for_submitted_submission(self):
        submission = self.create_submission(CleanupSubmission.Status.SUBMITTED)
        self.login_owner()

        response = self.client.get(reverse("submission_detail", args=[submission.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("delete_submission", args=[submission.pk]))
        self.assertNotContains(response, "Delete submission")

    def test_owner_does_not_see_delete_action_for_other_protected_statuses(self):
        protected_statuses = (
            CleanupSubmission.Status.PENDING,
            CleanupSubmission.Status.COMPLETED,
            CleanupSubmission.Status.NEEDS_CLEANUP,
        )
        self.login_owner()

        for status in protected_statuses:
            with self.subTest(status=status):
                submission = self.create_submission(status)
                response = self.client.get(reverse("submission_detail", args=[submission.pk]))

                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, reverse("delete_submission", args=[submission.pk]))
                self.assertNotContains(response, "Delete submission")
                submission.delete()

    def test_other_member_cannot_open_another_members_submission(self):
        submission = self.create_submission(
            CleanupSubmission.Status.IN_PROGRESS,
            member=self.other_member,
        )
        self.login_owner()

        response = self.client.get(reverse("submission_detail", args=[submission.pk]))

        self.assertEqual(response.status_code, 404)


class ReviewFormValidationTests(TestCase):
    def test_valid_approval_without_comments(self):
        form = ReviewForm(data={
            "decision": Review.Decision.APPROVED,
            "comments": "",
        })

        self.assertTrue(form.is_valid())

    def test_valid_return_with_comments(self):
        form = ReviewForm(data={
            "decision": Review.Decision.NEEDS_CLEANUP,
            "comments": "Please separate the remaining recyclable waste.",
        })

        self.assertTrue(form.is_valid())
        self.assertEqual(
            form.cleaned_data["comments"],
            "Please separate the remaining recyclable waste.",
        )

    def test_return_without_comments_is_invalid(self):
        form = ReviewForm(data={
            "decision": Review.Decision.NEEDS_CLEANUP,
            "comments": "   ",
        })

        self.assertFalse(form.is_valid())
        self.assertIn(
            "Explain what needs to be improved when returning a cleanup.",
            form.non_field_errors(),
        )

    def test_invalid_decision_is_rejected(self):
        form = ReviewForm(data={
            "decision": "invalid",
            "comments": "This should not be accepted.",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("decision", form.errors)


class InvalidReviewViewTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user(
            username="review-member",
            email="review-member@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.member,
            role=UserProfile.Role.CLEANUP_MEMBER,
        )
        self.reviewer = User.objects.create_user(
            username="reviewer",
            email="reviewer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.reviewer,
            role=UserProfile.Role.REVIEWER,
        )
        organizer = User.objects.create_user(
            username="review-organizer",
            email="review-organizer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=organizer,
            role=UserProfile.Role.ORGANIZER,
        )
        event = Event.objects.create(
            title="Reviewer Validation Event",
            event_date=date.today() + timedelta(days=5),
            venue="Auditorium",
            status=Event.Status.OPEN,
            created_by=organizer,
        )
        area = CleanupArea.objects.create(
            event=event,
            name="Main Hall",
        )
        AreaAssignment.objects.create(
            area=area,
            member=self.member,
            assigned_by=organizer,
        )
        self.submission = CleanupSubmission.objects.create(
            area=area,
            member=self.member,
            status=CleanupSubmission.Status.SUBMITTED,
            submitted_at=timezone.now(),
        )

    def test_return_without_comments_creates_no_review_or_status_change(self):
        self.client.login(username="reviewer", password="SafePass!2026")

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.NEEDS_CLEANUP,
                "comments": " ",
            },
        )

        self.assertRedirects(
            response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.SUBMITTED,
        )
        self.assertFalse(Review.objects.filter(submission=self.submission).exists())
        messages = list(response.wsgi_request._messages)
        self.assertTrue(
            any(
                "Explain what needs to be improved" in str(message)
                for message in messages
            )
        )


class ReviewerTransitionTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user(
            username="transition-member",
            email="transition-member@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.member,
            role=UserProfile.Role.CLEANUP_MEMBER,
        )
        self.reviewer = User.objects.create_user(
            username="transition-reviewer",
            email="transition-reviewer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.reviewer,
            role=UserProfile.Role.REVIEWER,
        )
        self.organizer = User.objects.create_user(
            username="transition-organizer",
            email="transition-organizer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.organizer,
            role=UserProfile.Role.ORGANIZER,
        )
        event = Event.objects.create(
            title="Reviewer Transition Event",
            event_date=date.today() + timedelta(days=5),
            venue="Library",
            status=Event.Status.OPEN,
            created_by=self.organizer,
        )
        area = CleanupArea.objects.create(
            event=event,
            name="Reading Area",
        )
        AreaAssignment.objects.create(
            area=area,
            member=self.member,
            assigned_by=self.organizer,
        )
        self.submission = CleanupSubmission.objects.create(
            area=area,
            member=self.member,
            status=CleanupSubmission.Status.SUBMITTED,
            submitted_at=timezone.now(),
        )

    def login_reviewer(self):
        self.client.login(
            username="transition-reviewer",
            password="SafePass!2026",
        )

    def test_reviewer_can_approve_submitted_cleanup(self):
        self.login_reviewer()

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.APPROVED,
                "comments": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.COMPLETED,
        )
        review = Review.objects.get(submission=self.submission)
        self.assertEqual(review.reviewer, self.reviewer)
        self.assertEqual(review.decision, Review.Decision.APPROVED)

    def test_reviewer_can_return_submitted_cleanup_with_comments(self):
        self.login_reviewer()
        original_submitted_at = self.submission.submitted_at

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.NEEDS_CLEANUP,
                "comments": "Please remove the remaining waste bags.",
            },
        )

        self.assertRedirects(
            response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.NEEDS_CLEANUP,
        )
        self.assertIsNone(self.submission.submitted_at)
        self.assertNotEqual(self.submission.submitted_at, original_submitted_at)
        review = Review.objects.get(submission=self.submission)
        self.assertEqual(review.comments, "Please remove the remaining waste bags.")

    def test_reviewer_cannot_review_non_submitted_record(self):
        self.submission.status = CleanupSubmission.Status.COMPLETED
        self.submission.save()
        self.login_reviewer()

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.APPROVED,
                "comments": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.COMPLETED,
        )
        self.assertFalse(Review.objects.filter(submission=self.submission).exists())

    def test_invalid_decision_creates_no_review_or_status_change(self):
        self.login_reviewer()

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": "invalid",
                "comments": "This is invalid.",
            },
        )

        self.assertRedirects(
            response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.SUBMITTED,
        )
        self.assertFalse(Review.objects.filter(submission=self.submission).exists())

    def test_repeated_review_request_creates_one_decision(self):
        self.login_reviewer()
        review_url = reverse("review_submission", args=[self.submission.pk])
        payload = {
            "decision": Review.Decision.APPROVED,
            "comments": "",
        }

        first_response = self.client.post(review_url, payload)
        second_response = self.client.post(review_url, payload)

        self.assertRedirects(
            first_response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.assertRedirects(
            second_response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.assertEqual(
            Review.objects.filter(submission=self.submission).count(),
            1,
        )

    def test_member_role_cannot_make_review_decision(self):
        self.client.login(
            username="transition-member",
            password="SafePass!2026",
        )

        response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.APPROVED,
                "comments": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.SUBMITTED,
        )
        self.assertFalse(Review.objects.filter(submission=self.submission).exists())


class ReviewerResubmissionCycleTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user(
            username="cycle-member",
            email="cycle-member@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.member,
            role=UserProfile.Role.CLEANUP_MEMBER,
        )
        self.reviewer = User.objects.create_user(
            username="cycle-reviewer",
            email="cycle-reviewer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=self.reviewer,
            role=UserProfile.Role.REVIEWER,
        )
        organizer = User.objects.create_user(
            username="cycle-organizer",
            email="cycle-organizer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(
            user=organizer,
            role=UserProfile.Role.ORGANIZER,
        )
        event = Event.objects.create(
            title="Resubmission Cycle Event",
            event_date=date.today() + timedelta(days=5),
            venue="Sports Complex",
            status=Event.Status.OPEN,
            created_by=organizer,
        )
        area = CleanupArea.objects.create(
            event=event,
            name="Track Area",
        )
        AreaAssignment.objects.create(
            area=area,
            member=self.member,
            assigned_by=organizer,
        )
        self.submission = CleanupSubmission.objects.create(
            area=area,
            member=self.member,
            status=CleanupSubmission.Status.SUBMITTED,
            submitted_at=timezone.now(),
            started_at=timezone.now(),
            notes="Initial cleanup notes.",
        )
        PhotoEvidence.objects.create(
            submission=self.submission,
            image=test_image_upload("initial-cleanup.jpg", "green"),
            caption="Initial evidence",
            uploaded_by=self.member,
        )

    def test_member_return_edit_resubmit_and_reviewer_approval_cycle(self):
        self.client.login(
            username="cycle-reviewer",
            password="SafePass!2026",
        )
        first_review_response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.NEEDS_CLEANUP,
                "comments": "Please add updated evidence and remove the remaining bags.",
            },
        )

        self.assertRedirects(
            first_review_response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.NEEDS_CLEANUP,
        )
        self.assertIsNone(self.submission.submitted_at)

        self.client.logout()
        self.client.login(
            username="cycle-member",
            password="SafePass!2026",
        )
        work_url = reverse("submission_page", args=[self.submission.pk])
        work_page_response = self.client.get(work_url)
        self.assertEqual(work_page_response.status_code, 200)
        self.assertContains(work_page_response, "Document your cleanup")

        resubmit_response = self.client.post(
            work_url,
            {
                "notes": "Updated cleanup notes and remaining waste removed.",
                "action": "submit",
                "photo": test_image_upload("updated-cleanup.jpg", "blue"),
            },
        )

        self.assertRedirects(
            resubmit_response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.SUBMITTED,
        )
        self.assertIsNotNone(self.submission.submitted_at)
        self.assertEqual(self.submission.photos.count(), 2)

        self.client.logout()
        self.client.login(
            username="cycle-reviewer",
            password="SafePass!2026",
        )
        second_review_response = self.client.post(
            reverse("review_submission", args=[self.submission.pk]),
            {
                "decision": Review.Decision.APPROVED,
                "comments": "Updated evidence is complete.",
            },
        )

        self.assertRedirects(
            second_review_response,
            reverse("submission_detail", args=[self.submission.pk]),
        )
        self.submission.refresh_from_db()
        self.assertEqual(
            self.submission.status,
            CleanupSubmission.Status.COMPLETED,
        )
        reviews = Review.objects.filter(submission=self.submission).order_by("reviewed_at")
        self.assertEqual(reviews.count(), 2)
        self.assertEqual(reviews[0].decision, Review.Decision.NEEDS_CLEANUP)
        self.assertEqual(reviews[1].decision, Review.Decision.APPROVED)


class CoreFeatureHardeningTests(TestCase):
    """Regression tests for ownership, validation, error pages and evidence cleanup."""

    def setUp(self):
        self._media_tmp = tempfile.TemporaryDirectory(prefix="hipos-test-media-")
        self.addCleanup(self._media_tmp.cleanup)
        self._media_override = override_settings(MEDIA_ROOT=self._media_tmp.name)
        self._media_override.enable()
        self.addCleanup(self._media_override.disable)

        self.member = User.objects.create_user(
            username="hardening-member",
            email="hardening-member@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.member, role=UserProfile.Role.CLEANUP_MEMBER)
        self.other_member = User.objects.create_user(
            username="hardening-other",
            email="hardening-other@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.other_member, role=UserProfile.Role.CLEANUP_MEMBER)
        self.reviewer = User.objects.create_user(
            username="hardening-reviewer",
            email="hardening-reviewer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.reviewer, role=UserProfile.Role.REVIEWER)
        self.organizer = User.objects.create_user(
            username="hardening-organizer",
            email="hardening-organizer@example.com",
            password="SafePass!2026",
        )
        UserProfile.objects.create(user=self.organizer, role=UserProfile.Role.ORGANIZER)

        self.event = Event.objects.create(
            title="Hardening Test Event",
            event_date=date.today() + timedelta(days=3),
            venue="Campus Hall",
            status=Event.Status.OPEN,
            created_by=self.organizer,
        )
        self.area = CleanupArea.objects.create(event=self.event, name="East Wing")
        AreaAssignment.objects.create(area=self.area, member=self.member, assigned_by=self.organizer)
        AreaAssignment.objects.create(area=self.area, member=self.other_member, assigned_by=self.organizer)
        self.submission = CleanupSubmission.objects.create(
            area=self.area,
            member=self.member,
            status=CleanupSubmission.Status.IN_PROGRESS,
            started_at=timezone.now(),
            notes="Original notes",
        )

    def test_valid_submission_input_persists_notes_and_photo(self):
        self.client.login(username="hardening-member", password="SafePass!2026")
        response = self.client.post(
            reverse("submission_page", args=[self.submission.pk]),
            {
                "notes": "Area cleaned and checked.",
                "action": "submit",
                "photo": test_image_upload("valid-evidence.jpg", "blue"),
            },
        )

        self.assertRedirects(response, reverse("submission_detail", args=[self.submission.pk]))
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, CleanupSubmission.Status.SUBMITTED)
        self.assertEqual(self.submission.notes, "Area cleaned and checked.")
        self.assertEqual(self.submission.photos.count(), 1)
        self.assertTrue(os.path.exists(self.submission.photos.get().image.path))

    def test_database_rejects_quantity_below_minimum(self):
        category = WasteCategory.objects.create(name="Constraint Test Waste")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WasteRecord.objects.create(
                    submission=self.submission,
                    category=category,
                    estimated_quantity=Decimal("0.00"),
                    unit=WasteRecord.Unit.BAGS,
                )

    def test_invalid_negative_quantity_is_not_saved(self):
        self.client.login(username="hardening-member", password="SafePass!2026")
        response = self.client.post(
            reverse("submission_page", args=[self.submission.pk]),
            {
                "notes": "Attempted invalid update.",
                "estimated_quantity": "-2",
                "action": "save",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.notes, "Original notes")
        self.assertEqual(self.submission.status, CleanupSubmission.Status.IN_PROGRESS)
        self.assertFalse(WasteRecord.objects.filter(submission=self.submission).exists())
        self.assertContains(response, "Ensure this value is greater than or equal to 0.01")

    def test_member_submission_work_page_requires_login(self):
        response = self.client.get(reverse("submission_page", args=[self.submission.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_member_cannot_view_another_members_submission_even_in_same_area(self):
        other_submission = CleanupSubmission.objects.create(
            area=self.area,
            member=self.other_member,
            status=CleanupSubmission.Status.IN_PROGRESS,
        )
        self.client.login(username="hardening-member", password="SafePass!2026")

        response = self.client.get(reverse("submission_detail", args=[other_submission.pk]))

        self.assertEqual(response.status_code, 404)

    def test_reviewer_can_view_a_members_submission(self):
        self.client.login(username="hardening-reviewer", password="SafePass!2026")
        response = self.client.get(reverse("submission_detail", args=[self.submission.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Original notes")

    def test_owner_can_access_own_photo_evidence(self):
        photo = PhotoEvidence.objects.create(
            submission=self.submission,
            image=test_image_upload("owned-evidence.jpg", "purple"),
            uploaded_by=self.member,
        )
        self.client.login(username="hardening-member", password="SafePass!2026")

        response = self.client.get(
            reverse("photo_evidence", args=[photo.pk])
        )

        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/jpeg")
        finally:
            response.close()

    def test_member_cannot_access_another_members_photo_evidence(self):
        other_submission = CleanupSubmission.objects.create(
            area=self.area,
            member=self.other_member,
            status=CleanupSubmission.Status.IN_PROGRESS,
        )
        photo = PhotoEvidence.objects.create(
            submission=other_submission,
            image=test_image_upload("private-evidence.jpg", "yellow"),
            uploaded_by=self.other_member,
        )
        self.client.login(username="hardening-member", password="SafePass!2026")

        response = self.client.get(reverse("photo_evidence", args=[photo.pk]))

        self.assertEqual(response.status_code, 404)

    def test_photo_evidence_requires_login(self):
        photo = PhotoEvidence.objects.create(
            submission=self.submission,
            image=test_image_upload("login-required-evidence.jpg", "black"),
            uploaded_by=self.member,
        )

        response = self.client.get(reverse("photo_evidence", args=[photo.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_deleting_submission_removes_physical_photo_file(self):
        photo = PhotoEvidence.objects.create(
            submission=self.submission,
            image=test_image_upload("delete-me.jpg", "red"),
            caption="Temporary proof",
            uploaded_by=self.member,
        )
        image_path = photo.image.path
        self.assertTrue(os.path.exists(image_path))
        self.client.login(username="hardening-member", password="SafePass!2026")

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("delete_submission", args=[self.submission.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertFalse(CleanupSubmission.objects.filter(pk=self.submission.pk).exists())
        self.assertFalse(os.path.exists(image_path))

    def test_invalid_submission_id_uses_custom_404_page(self):
        self.client.login(username="hardening-member", password="SafePass!2026")
        with self.settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "localhost"]):
            response = self.client.get("/submissions/999999/")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"ERROR 404", response.content)

    def test_custom_500_page_is_generic_and_does_not_expose_traceback(self):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        response = custom_500(request)
        self.assertEqual(response.status_code, 500)
        self.assertIn(b"Something went wrong.", response.content)
        self.assertNotIn(b"Traceback", response.content)
