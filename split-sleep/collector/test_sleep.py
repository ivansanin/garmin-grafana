import unittest

from sleep import match, reconcile, summarize


class SleepTest(unittest.TestCase):
    def test_match(self):
        a, b = {"start": 10, "end": 100}, {"start": 120, "end": 220}
        self.assertIs(match([a, b], 135, 220), b)
        self.assertIs(match([a, b], 130, 210), b)
        self.assertIsNone(match([a, b], 170, 270))
        self.assertIsNone(match([a, b], 0, 230))
        self.assertIsNone(match([a, b], 10, 220))

    def test_manual(self):
        data = {
            "dailySleepDTO": {
                "sleepStartTimestampGMT": 15000,
                "sleepEndTimestampGMT": 60000,
                "sleepWindowConfirmationType": "manually_confirmed",
            },
            "sleepLevels": [
                {
                    "startGMT": "1970-01-01T00:00:12",
                    "endGMT": "1970-01-01T00:01:00",
                    "activityLevel": 1,
                }
            ],
        }
        sessions = [{"start": 10, "end": 60}]
        reconcile(sessions, data)
        self.assertEqual(summarize(sessions[0])["asleep"], 45)
        other = [{"start": 70, "end": 90}]
        with self.assertLogs(level="WARNING"):
            reconcile(other, data)
        self.assertEqual(other, [{"start": 70, "end": 90}])
