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
        self.assertIn("execute t javascript", y._osa.scripts[-1])
        self.assertIn("Safari", y._osa.scripts[0])  # Safari wird zuerst gefragt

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


def two_row(title, browse_id=None, play=None, menu_play=None):
    it = {"title": {"runs": [{"text": title}]}, "subtitle": {"runs": [{"text": "Playlist"}, {"text": " • 12 Titel"}]},
          "thumbnailRenderer": {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": [
              {"url": "https://lh3.googleusercontent.com/s"}, {"url": "https://lh3.googleusercontent.com/l"}]}}}}
    if browse_id:
        it["navigationEndpoint"] = {"browseEndpoint": {"browseId": browse_id}}
    if menu_play:
        it["menu"] = {"menuRenderer": {"items": [{"x": {"watchEndpoint": {"videoId": "radio", "playlistId": menu_play}}}]}}
    if play:
        it["thumbnailOverlay"] = {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": {
            "playNavigationEndpoint": {"watchPlaylistEndpoint": {"playlistId": play}}}}}}
    return {"musicTwoRowItemRenderer": it}


def song_row(title, artist, video):
    return {"musicResponsiveListItemRenderer": {
        "overlay": {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": {
            "playNavigationEndpoint": {"watchEndpoint": {"videoId": video}}}}}},
        "flexColumns": [
            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": title}]}}},
            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Titel"}, {"text": " • "}, {"text": artist}]}}}]}}


class ParseTest(unittest.TestCase):
    def test_mediathek(self):
        data = {"contents": {"grid": {"items": [
            {"musicTwoRowItemRenderer": {"title": {"runs": [{"text": "Neue Playlist"}]},
                                         "navigationEndpoint": {"createPlaylistEndpoint": {}}}},
            two_row("Mag ich", browse_id="VLLM", menu_play="RDxyz"),
            two_row("Chill", browse_id="VLPLchill", play="PLchill")]}}}
        items = ytmusic.parse_items(data)
        self.assertEqual([i["title"] for i in items], ["Mag ich", "Chill"])
        self.assertEqual(items[0]["url"], "https://music.youtube.com/watch?list=LM")  # Menue (Radio) ignoriert
        self.assertEqual(items[1]["url"], "https://music.youtube.com/watch?list=PLchill")
        self.assertEqual(items[1]["image"], "https://lh3.googleusercontent.com/l")
        self.assertEqual(items[1]["sub"], "Playlist • 12 Titel")

    def test_suche_top_ergebnis_zuerst(self):
        card = {"musicCardShelfRenderer": {
            "title": {"runs": [{"text": "Tarkan"}]}, "subtitle": {"runs": [{"text": "Künstler"}]},
            "buttons": [{"b": {"watchPlaylistEndpoint": {"playlistId": "RDEMtarkan"}}}],
            "contents": [song_row("Şımarık", "Tarkan", "vid1")]}}
        data = {"sections": [{"shelf": {"contents": [song_row("Kuzu Kuzu", "Tarkan", "vid2")]}}, card]}
        items = ytmusic.parse_items(data)
        self.assertEqual(items[0]["title"], "Tarkan")
        self.assertEqual(items[0]["url"], "https://music.youtube.com/watch?list=RDEMtarkan")
        self.assertEqual({i["url"] for i in items[1:]},
                         {"https://music.youtube.com/watch?v=vid1", "https://music.youtube.com/watch?v=vid2"})
        self.assertEqual(items[1]["sub"] if items[1]["title"] == "Kuzu Kuzu" else items[2]["sub"], "Titel • Tarkan")


class AsyncTest(unittest.TestCase):
    def test_promise_ergebnis_wird_abgeholt(self):
        y = make({})
        calls = []

        def fake(js, timeout=5):
            calls.append(js)
            if len(calls) == 1:
                return "ok"
            return "WAIT" if len(calls) == 2 else 'OK:{"a":1}'
        y.run_js = fake
        ytmusic.time.sleep = lambda s: None
        try:
            self.assertEqual(y.api("browse", {"browseId": "x"}), {"a": 1})
        finally:
            ytmusic.time.sleep = __import__("time").sleep
        self.assertIn("/youtubei/v1/browse", calls[0])
        self.assertIn('"browseId": "x"', calls[0])

    def test_fehler_im_promise(self):
        y = make({})
        y.run_js = lambda js, timeout=5: "ok" if "Promise.resolve" in js else "ERR:YouTube Music antwortet mit Fehler 401"
        ytmusic.time.sleep = lambda s: None
        try:
            with self.assertRaises(RuntimeError):
                y.api("search", {"query": "a"})
        finally:
            ytmusic.time.sleep = __import__("time").sleep

    def test_mediathek_ergaenzt_lieblingssongs(self):
        y = make({})
        y.api = lambda ep, body: {"items": [two_row("Chill", browse_id="VLPLchill")]}
        self.assertEqual(y.library()[0]["url"], ytmusic.DEFAULT_URL)


class FakePlayer:
    def __init__(self, tab=True, up=True):
        self.tab, self.up, self.calls, self.nav = tab, up, [], []

    def available(self):
        return True

    def eval(self, js, timeout=15):
        if not self.up:
            raise ConnectionRefusedError()
        if not self.tab:
            raise RuntimeError("NOTAB")
        self.calls.append(js)
        return '{"a":1}' if "youtubei" in js else "ok"

    def navigate(self, url):
        self.nav.append(url)


class PlayerModeTest(unittest.TestCase):
    def make(self, player, mode="player"):
        osa = FakeOsa({})
        y = YouTubeMusic(osa, log=lambda *a: None, player=player, player_mode=lambda: mode)
        y._ensure_playing = lambda: None
        return y, osa

    def test_player_statt_applescript(self):
        p = FakePlayer()
        y, osa = self.make(p)
        self.assertEqual(y.run_js("1"), "ok")
        self.assertEqual(y.api("browse", {"browseId": "x"}), {"a": 1})  # ein Aufruf, kein Abholen
        self.assertEqual(len(p.calls), 2)
        self.assertEqual(osa.scripts, [])

    def test_abspielen_navigiert_im_player(self):
        p = FakePlayer()
        y, _ = self.make(p)
        y.play("PLabc")
        self.assertEqual(p.nav, ["https://music.youtube.com/watch?list=PLabc"])

    def test_player_aus_oder_ohne_tab_ist_notab(self):
        for p in (FakePlayer(up=False), FakePlayer(tab=False)):
            y, _ = self.make(p)
            with self.assertRaises(NoTab):
                y.run_js("1")
            self.assertIsNone(y.status())

    def test_browser_modus_nutzt_applescript(self):
        p = FakePlayer()
        y, osa = self.make(p, mode="browser")
        y._installed = [("Safari", "safari")]
        with self.assertRaises(NoTab):
            y.run_js("1")
        self.assertEqual(p.calls, [])
        self.assertTrue(osa.scripts)

    def test_standard_und_altes_auto_nutzen_browser(self):
        for mode in ("auto", "browser"):
            y, _ = self.make(FakePlayer(), mode=mode)
            self.assertFalse(y.use_player())
        y = YouTubeMusic(FakeOsa({}), log=lambda *a: None, player=FakePlayer())
        self.assertFalse(y.use_player())


class OpenNewTest(unittest.TestCase):
    def run_play(self, answers, apps):
        y = make(answers, apps=apps)
        y._ensure_playing = lambda: None
        calls = []
        orig = ytmusic.subprocess.run
        ytmusic.subprocess.run = lambda cmd, **kw: calls.append(cmd)
        try:
            y.play("PLabc")
        finally:
            ytmusic.subprocess.run = orig
        return calls

    def test_neuer_tab_im_laufenden_safari(self):
        # Chrome und Safari installiert, beide ohne YT-Tab, nur Safari laeuft
        calls = self.run_play({"Safari": "true"}, ("Safari", "Google Chrome"))
        self.assertEqual(calls, [["open", "-a", "Safari", "https://music.youtube.com/watch?list=PLabc"]])

    def test_ohne_laufenden_browser_standardbrowser(self):
        calls = self.run_play({}, ("Safari", "Google Chrome"))
        self.assertEqual(calls, [["open", "https://music.youtube.com/watch?list=PLabc"]])


if __name__ == "__main__":
    unittest.main()
