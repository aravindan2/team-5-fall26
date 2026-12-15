"""Ended events leave the upcoming lists before the hourly sync runs."""

from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from chatbot.tools import Toolbox
from events.filters import NYC_TIMEZONE
from events.models import Event

# Monday evening, between two hourly syncs.
NOW = datetime(2026, 12, 14, 18, 35, tzinfo=NYC_TIMEZONE)


def make_event(title, start, end, **fields):
    """Create a listed feed event that the sync still calls upcoming."""
    return Event.objects.create(
        guid=title,
        title=title,
        content_hash="",
        categories="Fitness",
        start_time=start,
        end_time=end,
        registration_url="https://example.com/register",
        **fields,
    )


class EndedEventsLeaveUpcomingTests(TestCase):
    """Every list agrees with the Ended label on the event itself."""

    @classmethod
    def setUpTestData(cls):
        hour = timedelta(hours=1)
        midnight = NOW.replace(hour=0, minute=0)
        cls.ended = make_event("Ended Zumba", NOW - hour, NOW - hour / 3)
        cls.running = make_event("Running Festival", NOW - hour, NOW + hour)
        cls.later = make_event("Later Yoga", NOW + hour, NOW + 2 * hour)
        cls.today_no_end = make_event("Today Open End", midnight, None)
        cls.past_no_end = make_event("Past Open End", midnight - hour, None)
        cls.no_times = make_event("No Times", None, None)
        cls.done = make_event(
            "Done Cleanup", NOW - 48 * hour, NOW - 47 * hour, status=Event.Status.DONE
        )
        cls.cancelled = make_event(
            "Cancelled Walk", NOW - 2 * hour, NOW - hour, status=Event.Status.CANCELLED
        )
        cls.open_events = {cls.running, cls.later, cls.today_no_end, cls.no_times}
        cls.over_events = {cls.ended, cls.past_no_end, cls.done}
        cls.user = get_user_model().objects.create_user(
            "endedcheck", "endedcheck@example.com", "pass12345"
        )

    def setUp(self):
        self.enterContext(patch("django.utils.timezone.now", return_value=NOW))

    def test_lists_match_has_ended(self):
        """The queries and the property use the same rule, with no overlap."""
        self.assertEqual(set(Event.objects.upcoming()), self.open_events)
        self.assertEqual(set(Event.objects.archived()), self.over_events)
        self.assertFalse(any(event.has_ended for event in self.open_events))
        self.assertTrue(all(event.has_ended for event in self.over_events))

    def test_home_page_moves_ended_events_to_the_archive(self):
        """The home page never shows an ended card under Upcoming events."""
        response = self.client.get(reverse("landing"))
        self.assertEqual(set(response.context["events"]), self.open_events)

        self.client.force_login(self.user)
        response = self.client.get(reverse("landing"))
        self.assertNotIn(self.ended, response.context["events"])
        self.assertIn(self.ended, response.context["archived_events"])

    def test_search_and_archive_pages(self):
        """Search leaves ended events out, and the archive has them at once."""
        response = self.client.get(reverse("search"), {"date_from": "2026-12-14"})
        self.assertIn(self.running, response.context["events"])
        self.assertNotIn(self.ended, response.context["events"])

        self.client.force_login(self.user)
        response = self.client.get(reverse("archived_events"))
        self.assertEqual(set(response.context["events"]), self.over_events)

    def test_assistant_does_not_suggest_ended_events(self):
        """The Parks Assistant only offers events people can still go to."""
        found = Toolbox(self.user).search_events(date_from="2026-12-14")
        titles = {event["title"] for event in found["events"]}
        self.assertIn("Running Festival", titles)
        self.assertNotIn("Ended Zumba", titles)
