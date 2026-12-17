"""Schutzschicht des Servers (Kopplung, Heimnetz, fremde Webseiten) mit dem Flask-Testclient."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import server  # noqa: E402
    import security  # noqa: E402
except ImportError:  # Flask fehlt (z. B. ohne .venv)
    server = None

IPAD = {"REMOTE_ADDR": "192.168.1.20"}
HOST = "192.168.1.5:8080"


@unittest.skipIf(server is None, "Flask nicht installiert")
class GuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.orig = (server.pairing, server.CONFIG_FILE, server.run_action, server.poll_state)
        server.pairing = security.Pairing(os.path.join(self.dir.name, "pairing.json"), log=lambda *a: None)
        server.CONFIG_FILE = os.path.join(self.dir.name, "config.json")
        self.ran = []
        server.run_action = lambda a: self.ran.append(a)
        with open(server.CONFIG_FILE, "w") as f:
            json.dump({"tiles": [{"id": "a", "action": {"type": "shell", "value": "say hallo"}}]}, f)
        server._own_ips.update(at=9e18, ips={"192.168.1.5"})
        self.c = server.app.test_client()

    def tearDown(self):
        server.pairing, server.CONFIG_FILE, server.run_action, server.poll_state = self.orig
        self.dir.cleanup()

    def get(self, path, env=IPAD, **kw):
        return self.c.get(path, environ_base=env, headers=kw.pop("headers", {"Host": HOST}), **kw)

    def post(self, path, body, env=IPAD, headers=None):
        h = {"Host": HOST, "Origin": "http://" + HOST}
        h.update(headers or {})
        return self.c.post(path, json=body, environ_base=env, headers=h)

    def pair(self):
        r = self.post("/api/pair", {"pin": server.pairing.pin})
        self.assertEqual(r.status_code, 200)
        return r.get_json()["token"]

    def test_page_is_public_api_is_not(self):
        self.assertEqual(self.get("/").status_code, 200)
        self.assertEqual(self.get("/api/config").status_code, 401)
        self.assertFalse(self.get("/api/pair/status").get_json()["paired"])

    def test_public_ip_and_foreign_host(self):
        self.assertEqual(self.get("/", env={"REMOTE_ADDR": "8.8.8.8"}).status_code, 403)
        self.assertEqual(self.get("/", headers={"Host": "evil.example.com:8080"}).status_code, 403)

    def test_pairing_cookie_and_header(self):
        self.assertEqual(self.post("/api/pair", {"pin": "x"}).status_code, 403)
        token = self.pair()
        self.assertEqual(self.get("/api/config").status_code, 200)  # Cookie vom Koppeln
        self.c = server.app.test_client()  # ohne Cookie
        self.assertEqual(self.get("/api/config").status_code, 401)
        r = self.get("/api/config", headers={"Host": HOST, security.HEADER: token})
        self.assertEqual(r.status_code, 200)

    def test_post_needs_header_not_cookie(self):
        token = self.pair()  # Cookie ist gesetzt
        body = {"action": {"type": "volume", "value": "up"}}
        self.assertEqual(self.post("/api/run", body).status_code, 401)
        r = self.post("/api/run", body, headers={security.HEADER: token})
        self.assertTrue(r.get_json()["ok"])

    def test_foreign_origin(self):
        token = self.pair()
        r = self.post("/api/run", {"action": {"type": "volume", "value": "up"}},
                      headers={security.HEADER: token, "Origin": "http://evil.example.com"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.ran, [])

    def test_scripts_only_from_mac(self):
        h = {security.HEADER: self.pair()}
        r = self.post("/api/run", {"action": {"type": "shell", "value": "say hallo"}}, headers=h)
        self.assertTrue(r.get_json()["ok"])  # gespeichert -> laeuft
        r = self.post("/api/run", {"action": {"type": "shell", "value": "rm -rf ~"}}, headers=h)
        self.assertFalse(r.get_json()["ok"])
        self.assertEqual(len(self.ran), 1)
        cfg = {"tiles": [{"id": "a", "action": {"type": "shell", "value": "say hallo"}, "label": "Neu"},
                         {"id": "b", "action": {"type": "applescript", "value": "beep"}}]}
        r = self.c.put("/api/config", json=cfg, environ_base=IPAD,
                       headers=dict(h, Host=HOST, Origin="http://" + HOST))
        self.assertEqual(r.status_code, 403)
        cfg["tiles"].pop()
        r = self.c.put("/api/config", json=cfg, environ_base=IPAD,
                       headers=dict(h, Host=HOST, Origin="http://" + HOST))
        self.assertEqual(r.status_code, 200)  # nur Beschriftung geaendert

    def test_mac_itself(self):
        local = {"REMOTE_ADDR": "127.0.0.1"}
        self.assertEqual(self.get("/api/config", env=local, headers={"Host": "localhost:8080"}).status_code, 200)
        r = self.c.post("/api/run", json={"action": {"type": "shell", "value": "echo neu"}}, environ_base=local,
                        headers={"Host": "localhost:8080", "Origin": "http://localhost:8080"})
        self.assertTrue(r.get_json()["ok"])
        r = self.c.post("/api/run", json={"action": {"type": "shell", "value": "echo neu"}}, environ_base=local,
                        headers={"Host": "localhost:8080", "Origin": "https://evil.example.com"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.get("/geraete", env=local, headers={"Host": "localhost:8080"}).status_code, 200)
        self.assertEqual(self.get("/geraete").status_code, 403)

    def test_spotify_redirect_back_is_allowed(self):
        local = {"REMOTE_ADDR": "127.0.0.1"}
        h = {"Host": "127.0.0.1:8080", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
        self.assertNotEqual(self.get("/api/spotify/callback?error=x", env=local, headers=h).status_code, 403)
        h["Sec-Fetch-Mode"] = "no-cors"  # <img> einer fremden Seite
        self.assertEqual(self.get("/api/state", env=local, headers=h).status_code, 403)


if __name__ == "__main__":
    unittest.main()
