import mimetypes

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import UserProfile
from accounts.utils import role_for
from .decorators import role_required
from .forms import AreaAssignmentForm, CleanupAreaForm, EventForm, ReviewForm, SubmissionEvidenceForm
from .models import AreaAssignment, CleanupArea, CleanupSubmission, Event, PhotoEvidence, Review, WasteRecord


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "core/home.html")


@login_required
def dashboard(request):
    role = role_for(request.user)
    if role == UserProfile.Role.ORGANIZER:
        return redirect("organizer_dashboard")
    if role == UserProfile.Role.REVIEWER:
        return redirect("reviewer_dashboard")
    return redirect("member_dashboard")


@role_required(UserProfile.Role.ORGANIZER)
def organizer_dashboard(request):
    events = Event.objects.all() if request.user.is_superuser else Event.objects.filter(created_by=request.user)
    events = events.annotate(area_count=Count("areas", distinct=True)).order_by("-event_date")
    context = {
        "events": events[:8],
        "total_events": events.count(),
        "total_areas": CleanupArea.objects.count() if request.user.is_superuser else CleanupArea.objects.filter(event__created_by=request.user).count(),
        "pending_reviews": CleanupSubmission.objects.filter(status=CleanupSubmission.Status.SUBMITTED).count(),
        "completed_areas": CleanupSubmission.objects.filter(status=CleanupSubmission.Status.COMPLETED).count(),
    }
    return render(request, "core/organizer_dashboard.html", context)


@role_required(UserProfile.Role.CLEANUP_MEMBER)
def member_dashboard(request):
    assigned_areas = CleanupArea.objects.filter(assignments__member=request.user).select_related("event").distinct()
    submissions = CleanupSubmission.objects.filter(member=request.user).select_related("area", "area__event")
    context = {
        "assigned_areas": assigned_areas,
        "submissions": submissions[:10],
        "open_events": Event.objects.filter(status=Event.Status.OPEN).order_by("event_date")[:6],
        "in_progress_count": submissions.filter(status=CleanupSubmission.Status.IN_PROGRESS).count(),
        "needs_cleanup_count": submissions.filter(status=CleanupSubmission.Status.NEEDS_CLEANUP).count(),
    }
    return render(request, "core/member_dashboard.html", context)


@role_required(UserProfile.Role.REVIEWER)
def reviewer_dashboard(request):
    pending = CleanupSubmission.objects.filter(status=CleanupSubmission.Status.SUBMITTED).select_related(
        "member", "area", "area__event"
    ).prefetch_related("photos", "waste_records")
    context = {
        "pending_submissions": pending,
        "pending_count": pending.count(),
        "completed_count": CleanupSubmission.objects.filter(status=CleanupSubmission.Status.COMPLETED).count(),
        "needs_cleanup_count": CleanupSubmission.objects.filter(status=CleanupSubmission.Status.NEEDS_CLEANUP).count(),
    }
    return render(request, "core/reviewer_dashboard.html", context)


@login_required
def event_list(request):
    events = Event.objects.all()
    if role_for(request.user) != UserProfile.Role.ORGANIZER and not request.user.is_superuser:
        events = events.exclude(status=Event.Status.DRAFT)
    selected_status = request.GET.get("status", "")
    if selected_status in dict(Event.Status.choices):
        events = events.filter(status=selected_status)
    return render(request, "core/event_list.html", {"events": events, "selected_status": selected_status, "status_choices": Event.Status.choices})


@login_required
def event_detail(request, pk):
    event = get_object_or_404(Event.objects.prefetch_related("areas__assignments__member", "areas__submissions"), pk=pk)
    if event.status == Event.Status.DRAFT and role_for(request.user) != UserProfile.Role.ORGANIZER and not request.user.is_superuser:
        raise PermissionDenied("This event is not published yet.")
    return render(request, "core/event_detail.html", {"event": event})


@role_required(UserProfile.Role.ORGANIZER)
def event_create(request):
    form = EventForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        event = form.save(commit=False)
        event.created_by = request.user
        event.save()
        messages.success(request, "Event created. You can now add cleanup areas and assign members.")
        return redirect("event_detail", pk=event.pk)
    return render(request, "core/event_form.html", {"form": form, "page_title": "Create event", "submit_label": "Create event"})


@role_required(UserProfile.Role.ORGANIZER)
def event_update(request, pk):
    event = get_object_or_404(Event, pk=pk)
    if not request.user.is_superuser and event.created_by_id != request.user.id:
        raise PermissionDenied("You can only edit events you created.")
    form = EventForm(request.POST or None, instance=event)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Event details updated.")
        return redirect("event_detail", pk=event.pk)
    return render(request, "core/event_form.html", {"form": form, "page_title": "Edit event", "submit_label": "Save changes", "event": event})


@role_required(UserProfile.Role.ORGANIZER)
def area_create(request, event_pk):
    event = get_object_or_404(Event, pk=event_pk)
    if not request.user.is_superuser and event.created_by_id != request.user.id:
        raise PermissionDenied("You can only manage cleanup areas for events you created.")
    form = CleanupAreaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        area = form.save(commit=False)
        area.event = event
        area.save()
        messages.success(request, "Cleanup area created. Assign members from the area page.")
        return redirect("area_detail", pk=area.pk)
    return render(request, "core/area_form.html", {"form": form, "event": event, "page_title": "Add cleanup area"})


@login_required
def area_detail(request, pk):
    area = get_object_or_404(CleanupArea.objects.select_related("event"), pk=pk)
    role = role_for(request.user)
    can_manage = request.user.is_superuser or (
        role == UserProfile.Role.ORGANIZER and area.event.created_by_id == request.user.id
    )
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied("Only the event organizer can change area assignments.")
        form = AreaAssignmentForm(request.POST)
        if form.is_valid():
            chosen = list(form.cleaned_data["members"])
            chosen_ids = {member.pk for member in chosen}
            # Assignment replacement is multi-step, so commit it atomically.
            with transaction.atomic():
                AreaAssignment.objects.filter(area=area).exclude(member_id__in=chosen_ids).delete()
                for member in chosen:
                    AreaAssignment.objects.get_or_create(
                        area=area,
                        member=member,
                        defaults={"assigned_by": request.user},
                    )
            messages.success(request, "Area assignments saved.")
            return redirect("area_detail", pk=area.pk)
    else:
        form = AreaAssignmentForm(initial={"members": list(area.assignments.values_list("member_id", flat=True))})

    # Members may see their own record only. Organizer and Reviewer roles can
    # inspect all records in the area, consistent with their workflow duties.
    submissions = area.submissions.select_related("member").prefetch_related("photos", "waste_records")
    if not request.user.is_superuser and role not in (UserProfile.Role.ORGANIZER, UserProfile.Role.REVIEWER):
        submissions = submissions.filter(member=request.user)

    context = {
        "area": area,
        "form": form,
        "can_manage": can_manage,
        "is_assigned": AreaAssignment.objects.filter(area=area, member=request.user).exists(),
        "submissions": submissions,
    }
    return render(request, "core/area_detail.html", context)


@role_required(UserProfile.Role.CLEANUP_MEMBER)
@require_POST
def start_cleanup(request, pk):
    area = get_object_or_404(CleanupArea.objects.select_related("event"), pk=pk)
    if not AreaAssignment.objects.filter(area=area, member=request.user).exists():
        messages.error(request, "You must be assigned to this area before starting cleanup.")
        return redirect("area_detail", pk=area.pk)

    # The unique area/member constraint and the row lock protect repeat requests.
    already_locked = False
    with transaction.atomic():
        submission, created = CleanupSubmission.objects.get_or_create(
            area=area,
            member=request.user,
            defaults={
                "status": CleanupSubmission.Status.IN_PROGRESS,
                "started_at": timezone.now(),
            },
        )
        submission = CleanupSubmission.objects.select_for_update().get(pk=submission.pk)
        if not created and submission.status in (
            CleanupSubmission.Status.SUBMITTED,
            CleanupSubmission.Status.COMPLETED,
        ):
            already_locked = True
        else:
            submission.status = CleanupSubmission.Status.IN_PROGRESS
            submission.submitted_at = None
            if not submission.started_at:
                submission.started_at = timezone.now()
            submission.save(update_fields=["status", "submitted_at", "started_at", "updated_at"])

    if already_locked:
        messages.info(request, "This cleanup has already been submitted or completed.")
        return redirect("submission_detail", pk=submission.pk)
    messages.success(request, "Cleanup started. Add your notes, waste estimate, and photo evidence.")
    return redirect("submission_page", pk=submission.pk)


@role_required(UserProfile.Role.CLEANUP_MEMBER)
def submission_page(request, pk):
    submission = get_object_or_404(
        CleanupSubmission.objects.select_related("area", "area__event"),
        pk=pk,
        member=request.user,
    )
    if not AreaAssignment.objects.filter(area=submission.area, member=request.user).exists():
        raise PermissionDenied("You are not assigned to this cleanup area.")
    if submission.status in (CleanupSubmission.Status.SUBMITTED, CleanupSubmission.Status.COMPLETED):
        messages.info(request, "This submission is locked while it is under review or completed.")
        return redirect("submission_detail", pk=submission.pk)

    form = SubmissionEvidenceForm(request.POST or None, request.FILES or None, initial={"notes": submission.notes})
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action", "save")
        if action not in {"save", "submit"}:
            form.add_error(None, "Choose either Save progress or Submit for review.")
        elif action == "submit" and not submission.photos.exists() and not form.cleaned_data.get("photo"):
            form.add_error("photo", "Upload at least one photo before submitting for review.")

        if form.is_valid():
            new_evidence = None
            try:
                # Notes/status, waste record and evidence metadata are one DB operation.
                with transaction.atomic():
                    submission.notes = form.cleaned_data["notes"]
                    if submission.status == CleanupSubmission.Status.NEEDS_CLEANUP:
                        submission.status = CleanupSubmission.Status.IN_PROGRESS
                        submission.submitted_at = None
                    if not submission.started_at:
                        submission.started_at = timezone.now()
                    if action == "submit":
                        submission.status = CleanupSubmission.Status.SUBMITTED
                        submission.submitted_at = timezone.now()
                    submission.save()

                    category = form.cleaned_data.get("waste_category")
                    quantity = form.cleaned_data.get("estimated_quantity")
                    if category and quantity is not None:
                        WasteRecord.objects.update_or_create(
                            submission=submission,
                            category=category,
                            defaults={
                                "estimated_quantity": quantity,
                                "unit": form.cleaned_data.get("unit") or WasteRecord.Unit.BAGS,
                                "notes": form.cleaned_data.get("waste_notes", ""),
                            },
                        )

                    photo = form.cleaned_data.get("photo")
                    if photo:
                        new_evidence = PhotoEvidence(
                            submission=submission,
                            image=photo,
                            caption=form.cleaned_data.get("caption", ""),
                            uploaded_by=request.user,
                        )
                        new_evidence.save()
            except Exception:
                # ImageField storage is not transactional; avoid leaving an uploaded
                # file behind if a later database write in the transaction fails.
                if new_evidence and new_evidence.image and new_evidence.image.name:
                    try:
                        new_evidence.image.storage.delete(new_evidence.image.name)
                    except Exception:  # pragma: no cover - depends on storage backend
                        pass
                raise

            if action == "submit":
                messages.success(request, "Cleanup submitted for reviewer verification.")
                return redirect("submission_detail", pk=submission.pk)
            messages.success(request, "Progress saved.")
            return redirect("submission_page", pk=submission.pk)
    return render(request, "core/submission_form.html", {"form": form, "submission": submission})


@login_required
def photo_evidence(request, pk):
    """Serve evidence files only to their owner or an authorized project role."""
    photo = get_object_or_404(
        PhotoEvidence.objects.select_related("submission__member", "submission__area__event"),
        pk=pk,
    )
    role = role_for(request.user)
    allowed = (
        request.user.is_superuser
        or role in (UserProfile.Role.ORGANIZER, UserProfile.Role.REVIEWER)
        or photo.submission.member_id == request.user.id
    )
    if not allowed:
        # A 404 avoids revealing whether a different user's evidence exists.
        raise Http404("Evidence not found.")
    try:
        image_file = photo.image.open("rb")
    except (FileNotFoundError, OSError) as exc:
        raise Http404("Evidence file is unavailable.") from exc
    content_type = mimetypes.guess_type(photo.image.name)[0] or "application/octet-stream"
    return FileResponse(image_file, content_type=content_type)


@login_required
def submission_detail(request, pk):
    role = role_for(request.user)
    submissions = CleanupSubmission.objects.select_related(
        "member", "area", "area__event"
    ).prefetch_related("photos", "waste_records", "reviews__reviewer")

    # Only staff-like project roles (Organizer/Reviewer) may inspect other
    # members' records. Being assigned to the same area is not ownership.
    if not request.user.is_superuser and role not in (UserProfile.Role.ORGANIZER, UserProfile.Role.REVIEWER):
        submissions = submissions.filter(member=request.user)
    submission = get_object_or_404(submissions, pk=pk)
    return render(request, "core/submission_detail.html", {"submission": submission})


@role_required(UserProfile.Role.CLEANUP_MEMBER)
@require_POST
def delete_submission(request, pk):
    if role_for(request.user) != UserProfile.Role.CLEANUP_MEMBER:
        messages.error(request, "Only Cleanup Members can delete cleanup submissions.")
        return redirect("dashboard")

    with transaction.atomic():
        submission = (
            CleanupSubmission.objects.select_for_update()
            .select_related("area")
            .filter(pk=pk, member=request.user)
            .first()
        )
        if submission is None:
            messages.error(request, "This cleanup submission could not be deleted.")
            return redirect("member_dashboard")
        if submission.status != CleanupSubmission.Status.IN_PROGRESS:
            messages.error(request, "Only in-progress cleanup submissions can be deleted.")
            return redirect("submission_detail", pk=submission.pk)
        area_pk = submission.area_id
        submission.delete()

    messages.success(request, "In-progress cleanup submission deleted.")
    return redirect("area_detail", pk=area_pk)


@role_required(UserProfile.Role.REVIEWER)
@require_POST
def review_submission(request, pk):
    if not request.user.is_superuser and role_for(request.user) != UserProfile.Role.REVIEWER:
        messages.error(request, "Only authorized Reviewers or administrators can make review decisions.")
        return redirect("dashboard")

    form = ReviewForm(request.POST)
    if not form.is_valid():
        error_messages = [
            str(error)
            for errors in form.errors.values()
            for error in errors
        ]
        for error in form.non_field_errors():
            error_messages.append(str(error))
        if error_messages:
            messages.error(request, " ".join(dict.fromkeys(error_messages)))
        else:
            messages.error(request, "Please choose a valid review decision.")
        return redirect("submission_detail", pk=pk)

    with transaction.atomic():
        submission = (
            CleanupSubmission.objects.select_for_update()
            .filter(pk=pk)
            .first()
        )
        if submission is None:
            messages.error(request, "This cleanup submission could not be found.")
            return redirect("reviewer_dashboard")
        if submission.status != CleanupSubmission.Status.SUBMITTED:
            messages.error(request, "Only submissions awaiting review can be reviewed.")
            return redirect("submission_detail", pk=submission.pk)

        review = form.save(commit=False)
        review.submission = submission
        review.reviewer = request.user
        review.save()

        if review.decision == Review.Decision.APPROVED:
            submission.status = CleanupSubmission.Status.COMPLETED
            messages.success(request, "Cleanup approved and marked completed.")
        else:
            submission.status = CleanupSubmission.Status.NEEDS_CLEANUP
            submission.submitted_at = None
            messages.warning(
                request,
                "Cleanup marked as needing more work. The assigned member can update and resubmit it.",
            )
        submission.save(update_fields=["status", "submitted_at", "updated_at"])

    return redirect("submission_detail", pk=submission.pk)
