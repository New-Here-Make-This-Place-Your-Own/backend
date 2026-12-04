import unittest
from datetime import datetime, timedelta, timezone

from app.services.hints import build_hints, category_text, direction_text, warmth_text

ISSUED = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
CENTRE = (-20.1609, 57.5012)  # Port Louis
PLACE = (-20.1449, 57.5160)   # about 2.4 km north-east


class HintScheduleTests(unittest.TestCase):
    def test_everything_locked_on_issue_day(self):
        hints = build_hints(ISSUED, ISSUED + timedelta(hours=3), "history", PLACE, CENTRE)
        self.assertEqual([h["kind"] for h in hints], ["category", "direction", "warmth"])
        self.assertTrue(all(not h["unlocked"] and h["text"] is None for h in hints))

    def test_hints_unlock_in_order(self):
        hints = build_hints(ISSUED, ISSUED + timedelta(days=3, minutes=1), "food", PLACE, CENTRE)
        self.assertEqual([h["unlocked"] for h in hints], [True, True, False])
        self.assertEqual(hints[0]["text"], "It's somewhere to eat or drink.")
        self.assertIn("north-east of the city centre", hints[1]["text"])

    def test_warmth_needs_the_user_position(self):
        later = ISSUED + timedelta(days=6)
        self.assertIsNone(build_hints(ISSUED, later, "park", PLACE, CENTRE)[2]["text"])
        near = (-20.1480, 57.5180)
        self.assertEqual(build_hints(ISSUED, later, "park", PLACE, CENTRE, near)[2]["text"],
                         "Very warm: less than 500 m away.")

    def test_texts_never_include_coordinates(self):
        for hint in build_hints(ISSUED, ISSUED + timedelta(days=7), "art", PLACE, CENTRE, CENTRE):
            self.assertNotIn("57.", hint["text"] or "")


class HintTextTests(unittest.TestCase):
    def test_unknown_category_falls_back(self):
        self.assertEqual(category_text(None), "It's a place locals walk past every day.")
        self.assertEqual(category_text("nature|food"), "It's somewhere green or close to the water.")

    def test_direction_near_centre(self):
        self.assertEqual(direction_text(CENTRE, CENTRE), "It's close to the city centre.")

    def test_warmth_bands(self):
        self.assertEqual(warmth_text(PLACE, PLACE), "You're standing right next to it.")
        self.assertEqual(warmth_text(PLACE, (-20.30, 57.60)), "Cold: more than 3 km away.")


if __name__ == "__main__":
    unittest.main()
