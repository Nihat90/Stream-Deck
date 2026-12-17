"""Kopplung, Heimnetz-Pruefung und Schutz vor neuen Befehlen ohne Mac testen."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import security  # noqa: E402


class NetTest(unittest.TestCase):
    def test_private_ip(self):
        for ok in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "127.0.0.1", "::1", "fe80::1%en0",
                   "fd12::3", "::ffff:192.168.0.7", "169.254.1.1"):
            self.assertTrue(security.private_ip(ok), ok)
        for bad in ("8.8.8.8", "100.64.0.1", "2a00:1450::1", "::ffff:8.8.8.8", "", "abc", "0.0.0.0"):
            self.assertFalse(security.private_ip(bad), bad)

    def test_host(self):
        names = {"localhost", "nihats-macbook.local"}
        for ok in ("192.168.1.5:8080", "localhost:8080", "[fe80::1]:8080", "Nihats-MacBook.local:8080",
                   "mac.local", "127.0.0.1"):
            self.assertTrue(security.host_allowed(ok, names), ok)
        for bad in ("evil.example.com:8080", "attacker.net", "", "192.168.1.5.nip.io:8080"):
            self.assertFalse(security.host_allowed(bad, names), bad)

    def test_origin(self):
        self.assertTrue(security.same_origin("http://192.168.1.5:8080", "192.168.1.5:8080"))
        self.assertFalse(security.same_origin("http://evil.com", "192.168.1.5:8080"))
        self.assertFalse(security.same_origin("http://192.168.1.5:8081", "192.168.1.5:8080"))


class ActionTest(unittest.TestCase):
    def test_dangerous(self):
        d = security.dangerous
        self.assertTrue(d({"type": "shell", "value": "ls"}))
        self.assertTrue(d({"type": "applescript", "value": "beep"}))
        self.assertTrue(d({"type": "open_url", "value": "file:///tmp/x.command"}))
        self.assertTrue(d({"type": "open_app", "value": "/tmp/evil.command"}))
        self.assertFalse(d({"type": "open_url", "value": "https://example.com"}))
        self.assertFalse(d({"type": "open_url", "value": "example.com"}))
        self.assertFalse(d({"type": "open_app", "value": "Spotify"}))
        self.assertFalse(d({"type": "volume", "value": "up"}))

    def test_config_change(self):
        old = {"tiles": [{"id": "a", "action": {"type": "shell", "value": "say hallo"}},
                         {"id": "b", "action": {"type": "open_app", "value": "Safari"}}]}
        same = json.loads(json.dumps(old))
        same["tiles"][0]["label"] = "Neu"           # Beschriftung aendern ist erlaubt
        same["tiles"].reverse()                     # Verschieben auch
        self.assertEqual(security.new_dangerous(old, same), [])
        removed = {"tiles": [old["tiles"][1]]}      # Loeschen auch
        self.assertEqual(security.new_dangerous(old, removed), [])
        changed = json.loads(json.dumps(old))
        changed["tiles"][0]["action"]["value"] = "rm -rf ~"
        self.assertEqual(len(security.new_dangerous(old, changed)), 1)
        added = json.loads(json.dumps(old))
        added["tiles"].append({"id": "c", "action": {"type": "applescript", "value": "beep"}})
        self.assertEqual(len(security.new_dangerous(old, added)), 1)

    def test_allowed_to_run(self):
        cfg = {"tiles": [{"action": {"type": "shell", "value": "say hallo"}}]}
        self.assertTrue(security.allowed_to_run({"type": "shell", "value": "say hallo"}, cfg))
        self.assertFalse(security.allowed_to_run({"type": "shell", "value": "say tschuess"}, cfg))
        self.assertTrue(security.allowed_to_run({"type": "media", "value": "next"}, cfg))


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "pairing.json")
        self.now = [1000.0]
        self.p = security.Pairing(self.path, log=lambda *a: None, clock=lambda: self.now[0])

    def tearDown(self):
        self.dir.cleanup()

    def test_pair_and_persist(self):
        pin = self.p.pin
        token, err = self.p.pair(pin, "iPad")
        self.assertIsNone(err)
        self.assertNotEqual(self.p.pin, pin)  # PIN gilt nur einmal
        self.assertEqual(self.p.check(token)["name"], "iPad")
        self.assertIsNone(self.p.check("falsch"))
        self.assertNotIn(token, open(self.path).read())  # nur der Hash steht in der Datei
        again = security.Pairing(self.path, log=lambda *a: None)  # Neustart
        self.assertIsNotNone(again.check(token))
        self.assertTrue(again.revoke(again.listing()[0]["id"]))
        self.assertIsNone(security.Pairing(self.path, log=lambda *a: None).check(token))

    def test_lockout(self):
        first = self.p.pin
        wrong = "000000" if first != "000000" else "111111"
        for _ in range(security.PIN_TRIES):
            token, err = self.p.pair(wrong, "x")
            self.assertIsNone(token)
        self.assertNotEqual(self.p.pin, first)       # neuer PIN nach zu vielen Fehlern
        token, err = self.p.pair(self.p.pin, "x")   # waehrend der Sperre geht auch der richtige nicht
        self.assertIsNone(token)
        self.assertIn("Sekunden", err)
        self.now[0] += security.LOCK_FIRST + 1
        token, err = self.p.pair(self.p.pin, "x")
        self.assertIsNotNone(token)


if __name__ == "__main__":
    unittest.main()
