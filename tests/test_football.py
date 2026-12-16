"""Spielplan-Auswertung fuer die Laufschrift ohne Internet testen."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import football  # noqa: E402

SAMPLE = {
    "team": {"id": "432", "displayName": "Galatasaray"},
    "events": [
        {"date": "2026-12-01T17:00Z", "league": {"name": "Turkish Super Lig"},
         "competitions": [{"status": {"type": {"completed": True, "state": "post"}}, "competitors": []}]},
        {"date": "2026-12-19T16:00Z", "league": {"name": "Turkish Super Lig"},
         "competitions": [{"venue": {"fullName": "RAMS Park"}, "status": {"type": {"completed": False, "state": "pre"}},
                           "competitors": [
                               {"homeAway": "home", "id": "432", "team": {"id": "432", "displayName": "Galatasaray"}},
                               {"homeAway": "away", "id": "3784", "team": {"id": "3784", "displayName": "Alanyaspor"}}]}]},
    ],
}
UCL = {
    "team": {"id": "432", "displayName": "Galatasaray"},
    "events": [
        {"date": "2026-12-17T20:00:00Z", "league": {"name": "UEFA Champions League"},
         "competitions": [{"status": {"type": {"state": "pre"}}, "competitors": [
             {"homeAway": "home", "team": {"id": "86", "displayName": "Real Madrid"}},
             {"homeAway": "away", "team": {"id": "432", "displayName": "Galatasaray"}}]}]},
    ],
}


class ParseTest(unittest.TestCase):
    def test_skips_finished_and_reads_game(self):
        name, games = football.parse(SAMPLE, "432")
        self.assertEqual(name, "Galatasaray")
        self.assertEqual(len(games), 1)
        g = games[0]
        self.assertEqual((g["home"], g["away"], g["league"], g["venue"]), ("Galatasaray", "Alanyaspor", "Süper Lig", "RAMS Park"))
        self.assertTrue(g["homeGame"])
        self.assertEqual(g["at"], 1797696000000)  # 19.12.2026 16:00 UTC

    def test_merges_competitions_sorted(self):
        def fake(url, timeout=0):
            if "tur.1/" in url:
                return SAMPLE
            if "uefa.champions/" in url:
                return UCL
            raise OSError("404")
        with mock.patch.object(football, "get_json", side_effect=fake):
            data = football.fetch("432")
        self.assertEqual([g["away"] for g in data["games"]], ["Galatasaray", "Alanyaspor"])
        self.assertEqual(data["games"][0]["league"], "Champions League")
        self.assertFalse(data["games"][0]["homeGame"])

    def test_all_failing_raises(self):
        with mock.patch.object(football, "get_json", side_effect=OSError("offline")):
            with self.assertRaises(RuntimeError):
                football.fetch("432")


if __name__ == "__main__":
    unittest.main()
