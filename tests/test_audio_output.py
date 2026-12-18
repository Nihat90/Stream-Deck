"""Tonausgang-Umschaltung ohne Mac testen."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audio_output import AudioOutput, pick_target  # noqa: E402

SPEAKERS = "MacBook Air-Lautsprecher"
BAR = "[AV] Samsung Soundbar Q60T"


class FakeMac:
    def __init__(self, outputs, current, paired=()):
        self.outputs = list(outputs)
        self.current = current
        self.paired = list(paired)
        self.calls = []

    def run(self, args, timeout=10):
        self.calls.append(args)
        tool, rest = os.path.basename(args[0]), args[1:]
        if tool == "SwitchAudioSource":
            if rest == ["-a", "-t", "output"]:
                return "\n".join(self.outputs) + "\n"
            if rest == ["-c", "-t", "output"]:
                return self.current + "\n"
            if rest[:3] == ["-t", "output", "-s"]:
                self.current = rest[3]
                return ""
        if tool == "blueutil":
            if rest[0] == "--paired":
                return json.dumps(self.paired)
            if rest[0] == "--connect":
                self.outputs.append(BAR)
            if rest[0] == "--disconnect":
                self.outputs = [o for o in self.outputs if o != BAR]
            return ""
        raise AssertionError(args)


def audio(fake, tools=("SwitchAudioSource", "blueutil")):
    return AudioOutput(run=fake.run, finder=lambda n: "/opt/homebrew/bin/" + n if n in tools else None,
                       sleep=lambda s: None)


class PickTest(unittest.TestCase):
    def test_wechsel(self):
        self.assertEqual(pick_target("Soundbar|MacBook", SPEAKERS), "Soundbar")
        self.assertEqual(pick_target("Soundbar|MacBook", BAR), "MacBook")
        self.assertEqual(pick_target("Soundbar", BAR), "Soundbar")


class SetTest(unittest.TestCase):
    def test_schaltet_auf_verbundene_soundbar(self):
        fake = FakeMac([SPEAKERS, BAR], SPEAKERS)
        self.assertEqual(audio(fake).set("soundbar|macbook"), BAR)
        self.assertEqual(fake.current, BAR)

    def test_zurueck_auf_lautsprecher(self):
        fake = FakeMac([SPEAKERS, BAR], BAR)
        self.assertEqual(audio(fake).set("Soundbar|MacBook"), SPEAKERS)

    def test_verbindet_bluetooth_wenn_noetig(self):
        fake = FakeMac([SPEAKERS], SPEAKERS, paired=[{"name": BAR, "address": "aa-bb-cc-dd-ee-ff"}])
        self.assertEqual(audio(fake).set("Soundbar"), BAR)
        self.assertIn(["/opt/homebrew/bin/blueutil", "--connect", "aa-bb-cc-dd-ee-ff"], fake.calls)

    def test_nicht_gekoppelt(self):
        fake = FakeMac([SPEAKERS], SPEAKERS, paired=[])
        with self.assertRaises(RuntimeError) as cm:
            audio(fake).set("Soundbar")
        self.assertIn("koppeln", str(cm.exception))

    def test_tool_fehlt(self):
        with self.assertRaises(RuntimeError) as cm:
            audio(FakeMac([], ""), tools=()).set("Soundbar")
        self.assertIn("brew install", str(cm.exception))


class ReleaseTest(unittest.TestCase):
    def test_trennt_verbundene_soundbar(self):
        fake = FakeMac([SPEAKERS, BAR], BAR, paired=[{"name": "[AV] Samsung Soundbar Q60T", "address": "aa-bb", "connected": True}])
        self.assertEqual(audio(fake).release("Soundbar"), "[AV] Samsung Soundbar Q60T")
        self.assertIn(["/opt/homebrew/bin/blueutil", "--disconnect", "aa-bb"], fake.calls)

    def test_nicht_verbunden_oder_ohne_blueutil(self):
        fake = FakeMac([SPEAKERS], SPEAKERS, paired=[{"name": "Soundbar", "address": "aa", "connected": False}])
        self.assertIsNone(audio(fake).release("Soundbar"))
        self.assertFalse(any("--disconnect" in c for c in fake.calls))
        self.assertIsNone(audio(fake, tools=("SwitchAudioSource",)).release("Soundbar"))


if __name__ == "__main__":
    unittest.main()
