"""Tests for Feature 2: create, edit and track LOST/FOUND posts with an
approximate time and an optional item photo.

Run with:  python manage.py test core
"""
import datetime
import io
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import ClaimApplication, ItemPost, PostStatusEvent, Profile

User = get_user_model()
PASSWORD = "TestOnly!Pass2026"
QUESTIONS = {
    "question_1": "What color is the cap?",
    "question_2": "What is written on the bottom?",
    "question_3": "What sticker is on the side?",
    "question_4": "Where did you last use it?",
    "question_5": "What is inside the front pocket?",
}
TEMP_MEDIA = tempfile.mkdtemp(prefix="findit-test-media-")


def image_file(name="item.png", fmt="PNG", color=(20, 120, 160), content_type=None):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buffer, format=fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type or f"image/{fmt.lower()}")


def yesterday():
    return timezone.localdate() - datetime.timedelta(days=1)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class FindItPostTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.owner = self.make_user("2026-1001", "Owner")
        self.other = self.make_user("2026-1002", "Other")
        self.staff = self.make_user("staff.test", "Staff", role=Profile.Role.STAFF)

    def make_user(self, username, name, role=Profile.Role.STUDENT):
        user = User.objects.create_user(username=username, first_name=name, password=PASSWORD)
        user.profile.role = role
        user.profile.save(update_fields=["role"])
        return user

    def post_data(self, **overrides):
        data = {
            "post_type": "LOST",
            "title": "Black umbrella",
            "description": "Compact folding umbrella with a curved handle.",
            "approximate_date": yesterday().isoformat(),
            "approximate_time": "14:30",
        }
        data.update(overrides)
        return data

    def create_via_form(self, user=None, **overrides):
        self.client.force_login(user or self.owner)
        before = set(ItemPost.objects.values_list("pk", flat=True))
        response = self.client.post(reverse("create-post"), self.post_data(**overrides))
        created = ItemPost.objects.exclude(pk__in=before)
        return response, created.first()


class CreatePostTests(FindItPostTestCase):
    def test_1_create_lost_post_with_date_and_time(self):
        response, post = self.create_via_form()
        self.assertIsNotNone(post, response.content[:500])
        self.assertRedirects(response, reverse("post-detail", args=[post.pk]), fetch_redirect_response=False)
        self.assertEqual(post.post_type, ItemPost.Type.LOST)
        self.assertEqual(post.approximate_date, yesterday())
        self.assertEqual(post.approximate_time, datetime.time(14, 30))
        self.assertEqual(post.status, ItemPost.Status.OPEN)
        self.assertTrue(PostStatusEvent.objects.filter(post=post, new_status=ItemPost.Status.OPEN).exists())

        detail = self.client.get(reverse("post-detail", args=[post.pk]))
        self.assertContains(detail, "Your post is live.")
        self.assertContains(detail, "2:30 PM")
        self.assertContains(detail, yesterday().strftime("%b"))
        self.assertContains(detail, "Open for Claim")

        home = self.client.get(reverse("home"))
        self.assertContains(home, "2:30 PM")
        my_posts = self.client.get(reverse("my-posts"))
        self.assertContains(my_posts, "2:30 PM")

    def test_2_create_found_post_with_photo(self):
        response, post = self.create_via_form(
            post_type="FOUND", title="Blue bottle", photo=image_file(), **QUESTIONS,
        )
        self.assertIsNotNone(post, response.content[:500])
        self.assertEqual(post.post_type, ItemPost.Type.FOUND)
        self.assertTrue(post.photo.name.startswith("item-photos/"))
        self.assertTrue(post.photo.storage.exists(post.photo.name))
        self.assertEqual(post.verification_questions.count(), 5)
        detail = self.client.get(reverse("post-detail", args=[post.pk]))
        self.assertContains(detail, post.photo.url)
        self.assertNotContains(detail, "No photo was added")

    def test_3_create_post_without_photo(self):
        response, post = self.create_via_form()
        self.assertIsNotNone(post)
        self.assertFalse(post.photo)
        detail = self.client.get(reverse("post-detail", args=[post.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "No photo was added")

    def test_time_is_optional(self):
        response, post = self.create_via_form(approximate_time="")
        self.assertIsNotNone(post)
        self.assertIsNone(post.approximate_time)

    def test_form_shows_time_picker_and_photo_encouragement(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("create-post"))
        self.assertContains(page, 'type="time"')
        self.assertContains(page, "Approximate time lost/found")
        self.assertContains(page, "Enter the estimated time when the item was lost or found.")
        self.assertContains(page, "Adding a photo is optional, but highly encouraged to help identify the item.")
        self.assertContains(page, "data-photo-preview")

    def test_time_without_date_is_rejected(self):
        response, post = self.create_via_form(approximate_date="")
        self.assertIsNone(post)
        self.assertContains(response, "Add the approximate date as well")

    def test_future_date_is_rejected(self):
        tomorrow = timezone.localdate() + datetime.timedelta(days=1)
        response, post = self.create_via_form(approximate_date=tomorrow.isoformat())
        self.assertIsNone(post)
        self.assertContains(response, "cannot be in the future")

    def test_invalid_time_is_rejected(self):
        response, post = self.create_via_form(approximate_time="25:99")
        self.assertIsNone(post)
        self.assertContains(response, "Enter a valid time")

    def test_non_image_upload_is_rejected(self):
        fake = SimpleUploadedFile("notes.png", b"this is not an image", content_type="image/png")
        response, post = self.create_via_form(photo=fake)
        self.assertIsNone(post)
        self.assertContains(response, "Upload a valid image")

    def test_gif_upload_is_rejected(self):
        response, post = self.create_via_form(photo=image_file("item.gif", fmt="GIF"))
        self.assertIsNone(post)
        self.assertContains(response, "Upload a JPG, PNG, or WebP exterior photo.")

    def test_oversized_upload_is_rejected(self):
        from . import validators
        original = validators.MAX_PHOTO_BYTES
        validators.MAX_PHOTO_BYTES = 10
        try:
            response, post = self.create_via_form(photo=image_file())
        finally:
            validators.MAX_PHOTO_BYTES = original
        self.assertIsNone(post)
        self.assertContains(response, "smaller than 5 MB")


class EditPostTests(FindItPostTestCase):
    def setUp(self):
        super().setUp()
        _, self.post = self.create_via_form(post_type="FOUND", photo=image_file(), **QUESTIONS)
        self.edit_url = reverse("edit-post", args=[self.post.pk])

    def edit_data(self, **overrides):
        data = self.post_data(
            post_type="FOUND",
            title="Blue bottle (updated)",
            description="Updated description.",
            approximate_date=(timezone.localdate() - datetime.timedelta(days=3)).isoformat(),
            approximate_time="09:05",
            **QUESTIONS,
        )
        data.update(overrides)
        return data

    def test_edit_form_prefills_time_and_shows_current_photo(self):
        page = self.client.get(self.edit_url)
        self.assertContains(page, 'value="14:30"')
        self.assertContains(page, "Current photo")
        self.assertContains(page, 'name="remove_photo"')

    def test_4_edit_title_description_date_time_and_replace_photo(self):
        old_name = self.post.photo.name
        storage = self.post.photo.storage
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.edit_url, self.edit_data(photo=image_file("new.jpg", fmt="JPEG")))
        self.assertRedirects(response, reverse("post-detail", args=[self.post.pk]), fetch_redirect_response=False)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Blue bottle (updated)")
        self.assertEqual(self.post.description, "Updated description.")
        self.assertEqual(self.post.approximate_date, timezone.localdate() - datetime.timedelta(days=3))
        self.assertEqual(self.post.approximate_time, datetime.time(9, 5))
        self.assertNotEqual(self.post.photo.name, old_name)
        self.assertTrue(storage.exists(self.post.photo.name))
        self.assertFalse(storage.exists(old_name), "the replaced photo file should be cleaned up")
        detail = self.client.get(reverse("post-detail", args=[self.post.pk]))
        self.assertContains(detail, "Your post was updated.")
        self.assertContains(detail, "9:05 AM")

    def test_edit_keeps_photo_when_none_chosen(self):
        old_name = self.post.photo.name
        self.client.post(self.edit_url, self.edit_data())
        self.post.refresh_from_db()
        self.assertEqual(self.post.photo.name, old_name)

    def test_edit_can_remove_photo(self):
        old_name = self.post.photo.name
        storage = self.post.photo.storage
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.edit_url, self.edit_data(remove_photo="on"))
        self.post.refresh_from_db()
        self.assertFalse(self.post.photo)
        self.assertFalse(storage.exists(old_name))

    def test_new_photo_wins_over_remove_checkbox(self):
        self.client.post(self.edit_url, self.edit_data(remove_photo="on", photo=image_file("again.png")))
        self.post.refresh_from_db()
        self.assertTrue(self.post.photo)

    def test_edit_can_clear_time(self):
        self.client.post(self.edit_url, self.edit_data(approximate_time=""))
        self.post.refresh_from_db()
        self.assertIsNone(self.post.approximate_time)

    def test_edit_works_when_photo_file_is_missing_from_disk(self):
        self.post.photo.storage.delete(self.post.photo.name)
        response = self.client.post(self.edit_url, self.edit_data())
        self.assertRedirects(response, reverse("post-detail", args=[self.post.pk]), fetch_redirect_response=False)


class TrackingTests(FindItPostTestCase):
    def test_5_status_shown_and_workflow_still_runs(self):
        _, post = self.create_via_form(post_type="FOUND", **QUESTIONS)
        detail_url = reverse("post-detail", args=[post.pk])
        self.assertContains(self.client.get(detail_url), "Open for Claim")

        # Claimant submits a claim -> Claim in Progress.
        self.client.force_login(self.other)
        answers = {f"answer_{q.pk}": "My answer" for q in post.verification_questions.all()}
        self.client.post(reverse("submit-claim", args=[post.pk]), answers)
        post.refresh_from_db()
        self.assertEqual(post.status, ItemPost.Status.CLAIM_IN_PROGRESS)
        claim = ClaimApplication.objects.get(post=post, claimant=self.other)

        # Finder marks it returned to the selected claimant.
        self.client.force_login(self.owner)
        self.client.post(reverse("returned", args=[post.pk]), {"claim_id": claim.pk})
        post.refresh_from_db()
        self.assertEqual(post.status, ItemPost.Status.RETURNED)

        # Claimant confirms receipt -> Claimed.
        self.client.force_login(self.other)
        self.client.post(reverse("claimed", args=[post.pk]))
        post.refresh_from_db()
        self.assertEqual(post.status, ItemPost.Status.CLAIMED)

        self.client.force_login(self.owner)
        detail = self.client.get(detail_url)
        self.assertContains(detail, "Claimed")
        self.assertContains(detail, "Status history")
        history = list(post.status_events.values_list("new_status", flat=True))
        for status in ["OPEN", "CLAIM_IN_PROGRESS", "RETURNED", "CLAIMED"]:
            self.assertIn(status, history)

    def test_turn_over_and_close(self):
        _, post = self.create_via_form(post_type="FOUND", **QUESTIONS)
        self.client.force_login(self.staff)
        self.client.post(reverse("turnover", args=[post.pk]))
        post.refresh_from_db()
        self.assertEqual(post.status, ItemPost.Status.TURNED_OVER)
        self.client.post(reverse("close-post", args=[post.pk]), {"reason": "Test"})
        post.refresh_from_db()
        self.assertEqual(post.status, ItemPost.Status.CLOSED)


class PermissionTests(FindItPostTestCase):
    def setUp(self):
        super().setUp()
        _, self.post = self.create_via_form(post_type="FOUND", **QUESTIONS)

    def test_6_other_user_cannot_edit(self):
        self.client.force_login(self.other)
        url = reverse("edit-post", args=[self.post.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.post(url, self.post_data(title="Hacked"))
        self.assertEqual(response.status_code, 403)
        self.post.refresh_from_db()
        self.assertNotEqual(self.post.title, "Hacked")

    def test_edit_button_hidden_from_users_who_cannot_edit(self):
        edit_url = reverse("edit-post", args=[self.post.pk])
        detail_url = reverse("post-detail", args=[self.post.pk])
        self.assertContains(self.client.get(detail_url), edit_url)
        for user in (self.other, self.staff):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(detail_url), edit_url)

    def test_anonymous_user_cannot_create_or_edit(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("create-post")).status_code, 302)
        self.assertEqual(self.client.get(reverse("edit-post", args=[self.post.pk])).status_code, 302)

    def test_staff_only_actions_stay_protected(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("turnover", args=[self.post.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("close-post", args=[self.post.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("remove-post", args=[self.post.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("staff-dashboard")).status_code, 403)
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, ItemPost.Status.OPEN)
        self.assertFalse(self.post.is_archived)


class ExistingRecordTests(FindItPostTestCase):
    def test_7_old_post_without_time_or_photo_loads(self):
        old = ItemPost.objects.create(
            author=self.owner, post_type=ItemPost.Type.LOST,
            title="Old post", description="Made before approximate_time existed.",
        )
        self.assertIsNone(old.approximate_time)
        detail = self.client.get(reverse("post-detail", args=[old.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Not provided")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)
        self.assertEqual(self.client.get(reverse("my-posts")).status_code, 200)
        self.assertEqual(self.client.get(reverse("edit-post", args=[old.pk])).status_code, 200)

    def test_old_post_with_date_only_shows_date(self):
        old = ItemPost.objects.create(
            author=self.owner, post_type=ItemPost.Type.LOST, title="Date only",
            description="x", approximate_date=yesterday(),
        )
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("home")), yesterday().strftime("%b"))
