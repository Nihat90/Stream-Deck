"""Test ohne Mac: osascript wird durch eine Attrappe ersetzt.  python3 -m unittest discover tests"""
import os
import re
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from photos_library import PhotosLibrary  # noqa: E402


class FakePhotos:
    def __init__(self):
        self.items = [("A/L0/001", "IMG_1.HEIC"), ("B/L0/001", "clip.MOV"), ("C/L0/001", "IMG_3.jpg"),
                      ("D/L0/001", "offline.jpg")]
        self.calls = []

    def __call__(self, script, timeout):
        self.calls.append(script)
        if "set jobs to" in script:
            out = []
            for mid, dest in re.findall(r'\{"([^"]+)", "([^"]+)"\}', script):
                if mid.startswith("D"):
                    out.append("ERR\t%s\tiCloud offline" % mid)
                    continue
                open(os.path.join(dest, "x.jpeg"), "w").close()
                out.append("OK\t" + mid)
            return "\n".join(out)
        if "findAlbum(application" in script:
            return "\n".join("%s\t%s" % i for i in self.items)
        return "ALB1\tUrlaub / Italien\nALB2\tFavoriten"


class PhotosLibraryTest(unittest.TestCase):
    def wait(self, lib, aid):
        for _ in range(100):
            if not lib.albums[aid]["syncing"]:
                return
            time.sleep(0.02)

    def test_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakePhotos()
            lib = PhotosLibrary(tmp, log=lambda *a: None, runner=fake)
            self.assertEqual([a["name"] for a in lib.list_albums()], ["Favoriten", "Urlaub / Italien"])
            names, st = lib.photos("ALB1")
            self.wait(lib, "ALB1")
            names, st = lib.photos("ALB1")
            self.assertEqual(names, ["A_L0_001", "C_L0_001"])  # Video und Offline-Bild fehlen
            self.assertEqual(st["total"], 3)
            self.assertTrue(lib.file_for("ALB1", "A_L0_001").endswith("x.jpeg"))
            self.assertIsNone(lib.file_for("ALB1", "../../etc"))
            # Bild aus dem Album entfernt -> Zwischenspeicher raeumt auf
            fake.items = fake.items[2:]
            lib.albums["ALB1"]["at"] = 0
            lib.photos("ALB1")
            self.wait(lib, "ALB1")
            self.assertEqual(lib.photos("ALB1")[0], ["C_L0_001"])
            # Fehlgeschlagenes Bild nicht sofort erneut exportieren
            exports = [c for c in fake.calls if "set jobs to" in c]
            self.assertFalse(any("D/L0/001" in c for c in exports[1:]))


if __name__ == "__main__":
    unittest.main()
