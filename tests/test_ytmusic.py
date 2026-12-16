"""YouTube-Music-Steuerung ohne Mac testen: osascript wird durch eine Attrappe ersetzt."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ytmusic  # noqa: E402
from ytmusic import NoTab, YouTubeMusic, normalize_url  # noqa: E402


class NormalizeTest(unittest.TestCase):
    def test_leer_gibt_lieblingssongs(self):
        self.assertEqual(normalize_url(""), ytmusic.DEFAULT_URL)

    def test_playlist_seite_wird_abspielbar(self):
        self.assertEqual(normalize_url("https://music.youtube.com/playlist?list=PLabc_1-2&si=xyz"),
                         "https://music.youtube.com/watch?list=PLabc_1-2")

    def test_youtube_watch_link(self):
        self.assertEqual(normalize_url("https://www.youtube.com/watch?v=abc123&list=RDabc&t=5"),
                         "https://music.youtube.com/watch?v=abc123&list=RDabc")

    def test_kurzlink(self):
        self.assertEqual(normalize_url("https://youtu.be/abc123?si=x"), "https://music.youtube.com/watch?v=abc123")

    def test_nackte_id(self):
        self.assertEqual(normalize_url("OLAK5uy_kXYZ"), "https://music.youtube.com/watch?list=OLAK5uy_kXYZ")
        self.assertEqual(normalize_url("VLPL123"), "https://music.youtube.com/watch?list=PL123")

    def test_andere_seite_bleibt(self):
        self.assertEqual(normalize_url("music.youtube.com/browse/MPREb_x"), "https://music.youtube.com/browse/MPREb_x")

    def test_fremde_adresse(self):
        with self.assertRaises(ValueError):
            normalize_url("https://example.com/watch?v=1")


class FakeOsa:
    def __init__(self, answers):
        self.answers = answers  # App-Name -> Antwort oder Exception
        self.scripts = []

    def __call__(self, script, timeout=5):
        self.scripts.append(script)
        for app, ans in self.answers.items():
            if 'application "%s" is running' % app in script:
                if isinstance(ans, Exception):
                    raise ans
                return ans
        return "NOTAB"


def make(answers, apps=("Safari",)):
    y = YouTubeMusic(FakeOsa(answers), log=lambda *a: None)
    y._installed = [b for b in ytmusic.BROWSERS if b[0] in apps]
    return y


class TabTest(unittest.TestCase):
    def test_status_aus_chrome(self):
        y = make({"Google Chrome": '{"playing":true,"title":"Song","artist":"Band","pos":3.7,"len":200,'
                                   '"art":"https://lh3.googleusercontent.com/x"}'},
                 apps=("Google Chrome", "Safari"))
        s = y.status()
        self.assertEqual(s["title"], "Song")
        self.assertTrue(s["playing"])
        self.assertEqual(s["art"], "https://lh3.googleusercontent.com/x")
        self.assertIn("execute t javascript", y._osa.scripts[0])

    def test_safari_nutzt_do_javascript(self):
        y = make({"Safari": "ok"})
        self.assertEqual(y.run_js("1"), "ok")
        self.assertIn("do JavaScript", y._osa.scripts[0])

    def test_kein_tab(self):
        y = make({})
        with self.assertRaises(NoTab):
            y.run_js("1")
        self.assertIsNone(y.status())

    def test_javascript_aus_gibt_hinweis_und_pausiert(self):
        y = make({"Safari": RuntimeError("You must enable 'Allow JavaScript from Apple Events'")})
        with self.assertRaises(RuntimeError) as cm:
            y.run_js("1")
        self.assertIn("Apple Events erlauben", str(cm.exception))
        n = len(y._osa.scripts)
        self.assertIsNone(y.status())  # keine neuen osascript-Aufrufe fuer 30 s
        self.assertEqual(len(y._osa.scripts), n)

    def test_weiter_faellt_auf_medientaste_zurueck(self):
        y = make({"Safari": RuntimeError("JavaScript is turned off")})
        keys = []
        y._osa_jxa = keys.append
        y.control("next")
        self.assertEqual(len(keys), 1)
        self.assertIn("(17 << 16)", keys[0])

    def test_pause_ohne_tab_ist_still(self):
        make({}).control("pause")

    def test_unbekannter_befehl(self):
        with self.assertRaises(ValueError):
            make({}).control("lauter")


if __name__ == "__main__":
    unittest.main()
