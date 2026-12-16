"""Senderlisten ohne Netz testen."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import radio  # noqa: E402


def st(name, url, codec="MP3", **kw):
    d = {"stationuuid": name, "name": name, "url_resolved": url, "codec": codec, "favicon": "https://x/logo.png",
         "tags": "pop,rock", "bitrate": 128}
    d.update(kw)
    return d


class CleanTest(unittest.TestCase):
    def test_filter(self):
        out = radio.clean([
            st("Kral FM", "https://kral.example/stream"),
            st("Kral  FM", "https://kral2.example/stream"),            # doppelt
            st("Ogg Radio", "https://ogg.example/s", codec="OGG"),      # spielt Safari nicht
            st("Liste", "https://x.example/radio.pls"),                 # Playlist-Datei
            st("HLS", "https://hls.example/a.m3u8", codec="UNKNOWN", hls=1),
            st("Kaputt", "ftp://x"),
        ])
        self.assertEqual([s["name"] for s in out], ["Kral FM", "HLS"])
        self.assertEqual(out[0]["info"], "pop · 128 kbit/s")
        self.assertEqual(out[0]["logo"], "https://x/logo.png")


class RadioTest(unittest.TestCase):
    def test_land_und_cache(self):
        calls = []

        def fetch(q):
            calls.append(q)
            return [st("SWR3", "https://swr3.example/live.mp3")]
        r = radio.Radio(fetch=fetch)
        self.assertEqual(r.country("de")[0]["name"], "SWR3")
        r.country("DE")
        self.assertEqual(len(calls), 1)
        self.assertIn("countrycode=DE", calls[0])

    def test_suche(self):
        r = radio.Radio(fetch=lambda q: [st("Power Türk", "https://p.example/s")] if "name=power" in q else [])
        self.assertEqual(r.search("power")[0]["name"], "Power Türk")
        self.assertEqual(r.search("  "), [])

    def test_ungueltiges_land(self):
        with self.assertRaises(radio.RadioError):
            radio.Radio(fetch=lambda q: []).country("1")


if __name__ == "__main__":
    unittest.main()
