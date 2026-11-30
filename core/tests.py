from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserProfile
from .models import AreaAssignment, CleanupArea, CleanupSubmission, Event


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

    def test_other_member_does_not_see_delete_action(self):
        submission = self.create_submission(
            CleanupSubmission.Status.IN_PROGRESS,
            member=self.other_member,
        )
        self.login_owner()

        response = self.client.get(reverse("submission_detail", args=[submission.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("delete_submission", args=[submission.pk]))
        self.assertNotContains(response, "Delete submission")
