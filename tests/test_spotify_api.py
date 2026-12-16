"""Spotify-Anbindung ohne Netz testen: urlopen wird durch eine Attrappe ersetzt."""
import io
import json
import os
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import spotify_api  # noqa: E402


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=None, context=None):
    url = req.full_url
    if url == spotify_api.TOKEN_URL:
        form = parse_qs(req.data.decode())
        assert form["client_id"] == ["abc"]
        if form["grant_type"] == ["authorization_code"]:
            assert form["code_verifier"][0]
        body = {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}
    elif url.endswith("/me"):
        body = {"display_name": "Nihat"}
    elif "/me/playlists" in url and "offset" not in url:
        assert req.headers["Authorization"] == "Bearer AT"
        body = {"items": [{"id": "p1", "name": "Chill", "uri": "spotify:playlist:p1",
                           "images": [{"url": "big", "width": 640}, {"url": "mid", "width": 300}, {"url": "small", "width": 60}],
                           "items": {"total": 42}, "owner": {"display_name": "Nihat"}}],
                "next": spotify_api.API + "/me/playlists?offset=50"}
    else:
        body = {"items": [{"id": "p2", "name": "Alt", "uri": "spotify:playlist:p2", "images": None,
                           "tracks": {"total": 7}}], "next": None}
    return FakeResp(json.dumps(body).encode())


class SpotifyTest(unittest.TestCase):
    def test_flow(self):
        spotify_api.urlopen = fake_urlopen
        with tempfile.TemporaryDirectory() as tmp:
            sp = spotify_api.SpotifyWeb(tmp, 8080, log=lambda *a: None)
            self.assertFalse(sp.status()["configured"])
            with open(os.path.join(tmp, "spotify.json"), "w") as f:
                json.dump({"client_id": "abc"}, f)
            self.assertEqual(sp.status(), {"configured": True, "connected": False, "user": None,
                                           "redirect": "http://127.0.0.1:8080/api/spotify/callback"})
            q = parse_qs(urlparse(sp.login_url()).query)
            self.assertEqual(q["code_challenge_method"], ["S256"])
            with self.assertRaises(spotify_api.SpotifyError):
                sp.callback("CODE", "falscher-state")
            sp.callback("CODE", q["state"][0])
            self.assertTrue(sp.status()["connected"])
            self.assertEqual(sp.status()["user"], "Nihat")
            pls = sp.playlists()
            self.assertEqual([p["name"] for p in pls], ["Chill", "Alt"])
            self.assertEqual(pls[0]["image"], "mid")
            self.assertEqual([p["count"] for p in pls], [42, 7])
            sp.logout()
            self.assertFalse(sp.status()["connected"])


if __name__ == "__main__":
    unittest.main()
