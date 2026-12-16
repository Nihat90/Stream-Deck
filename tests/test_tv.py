"""YouTube auf dem Fernseher ohne Netz testen."""
import asyncio
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tv  # noqa: E402
import ytmusic  # noqa: E402


class FakeApi:
    def __init__(self):
        self.cmds = []

    async def _command(self, cmd, params=None):
        self.cmds.append((cmd, params))
        return True

    async def pause(self):
        self.cmds.append(("pause", None))
        return True

    async def play(self):
        self.cmds.append(("play", None))
        return True

    async def next(self):
        self.cmds.append(("next", None))
        return True


def make():
    t = tv.TvYouTube(tempfile.mkdtemp(), log=lambda *a: None)
    api = FakeApi()

    async def connect():
        return api
    t._connect = connect
    t._run = lambda coro, timeout=20: asyncio.run(coro)
    return t, api


class TvTest(unittest.TestCase):
    def test_song(self):
        t, api = make()
        t.play("https://music.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(api.cmds, [("setPlaylist", {"videoId": "abcdefghijk", "currentTime": "0"})])

    def test_playlist_holt_erstes_video(self):
        t, api = make()
        fetch = lambda url: 'xx "videoId":"AAAAAAAAAAA" yy "videoId":"BBBBBBBBBBB"'
        t.play("https://music.youtube.com/watch?list=PLxyz", fetch=fetch)
        self.assertEqual(api.cmds[0][1], {"videoId": "AAAAAAAAAAA", "currentTime": "0",
                                          "listId": "PLxyz", "currentIndex": "0"})

    def test_lieblingssongs_geht_nicht(self):
        t, api = make()
        with self.assertRaises(tv.TvError):
            t.play("https://music.youtube.com/watch?list=LM")
        self.assertEqual(api.cmds, [])

    def test_private_playlist(self):
        t, _ = make()
        with self.assertRaises(tv.TvError):
            t.play("https://music.youtube.com/watch?list=PLprivat", fetch=lambda url: "<html></html>")

    def test_playpause_je_nach_zustand(self):
        t, api = make()
        t.control("playpause")
        if tv.State is not None:
            t._update(state=tv.State.Playing)
            t.control("playpause")
            self.assertEqual([c[0] for c in api.cmds], ["play", "pause"])
        t.control("next")
        self.assertEqual(api.cmds[-1][0], "next")

    def test_status_mit_titel(self):
        t, _ = make()
        self.assertIsNone(t.status())
        t._update(video="abcdefghijk", pos=12, len=200)
        fetch = lambda url: json.dumps({"title": "Kuzu Kuzu", "author_name": "Tarkan - Topic"})
        s = t.status(fetch=fetch)
        self.assertEqual((s["title"], s["artist"], s["len"]), ("Kuzu Kuzu", "Tarkan", 200))
        self.assertIn("abcdefghijk", s["art"])

    def test_code_pruefen(self):
        t, _ = make()
        with self.assertRaises(tv.TvError):
            t.pair("12")


class DirectSearchTest(unittest.TestCase):
    def test_suche_ohne_browser(self):
        seen = {}

        def fetch(body):
            seen.update(json.loads(body))
            return {"x": [{"musicResponsiveListItemRenderer": {
                "overlay": {"a": {"watchEndpoint": {"videoId": "vid1"}}},
                "flexColumns": [{"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Song"}]}}}]}}]}
        r = ytmusic.search_direct("tarkan", fetch=fetch)
        self.assertEqual(seen["query"], "tarkan")
        self.assertEqual(seen["context"]["client"]["clientName"], "WEB_REMIX")
        self.assertEqual(r[0]["url"], "https://music.youtube.com/watch?v=vid1")


if __name__ == "__main__":
    unittest.main()
