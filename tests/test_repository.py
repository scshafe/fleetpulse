"""Repository checks: the skeleton's parts exist and the brief's rules hold."""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", ".venv", "node_modules", "build", ".build", "DerivedData"}
# A tailnet hostname ends in the label before "ts.net". The only label
# allowed is the placeholder "<tailnet>" (docs/brief.md: never write the
# tailnet's name).
SUFFIX = ".ts" + ".net"  # split so this file does not match itself
TS_NET = re.compile(r"([A-Za-z0-9<>_-]+)" + re.escape(SUFFIX) + r"\b")
PLACEHOLDER = "<tailnet>"
# Signing and push material never enters git (docs/brief.md).
SECRET_SUFFIXES = (".p8", ".p12", ".mobileprovision", ".pem", ".key")


def walk():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            yield os.path.join(dirpath, name)


def text_files():
    for path in walk():
        try:
            with open(path, encoding="utf-8") as handle:
                yield os.path.relpath(path, ROOT), handle.read()
        except (UnicodeDecodeError, OSError):
            continue


class SkeletonTest(unittest.TestCase):
    def test_parts_exist(self):
        for part in ("ios", "server"):
            with self.subTest(part=part):
                self.assertTrue(
                    os.path.isfile(os.path.join(ROOT, part, "README.md")),
                    f"{part}/README.md is missing",
                )

    def test_brief_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "brief.md")))


IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


class DesignTest(unittest.TestCase):
    """docs/design.md answers the brief: every open question has a decision."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "docs", "design.md"), encoding="utf-8") as handle:
            cls.text = handle.read()

    def test_owner_decisions_cover_every_open_question(self):
        self.assertIn("\n## Owner decisions\n", self.text)
        for number in range(1, 13):
            with self.subTest(decision=number):
                self.assertRegex(self.text, rf"(?m)^### D{number}\. ")

    def test_each_decision_is_recorded_with_its_alternatives(self):
        body = self.text.split("\n## Owner decisions\n", 1)[1]
        parts = re.split(r"(?m)^### D\d+\. ", body)[1:]
        self.assertEqual(len(parts), 12)
        for index, part in enumerate(parts, 1):
            with self.subTest(decision=index):
                self.assertIn("**Decided 2026-11-30", part)
                self.assertRegex(part, r"Alternatives?:?\*{0,2}")

    def test_brief_sections_are_answered(self):
        for heading in ("## 3. How the brief's points are met", "## 15. Milestones"):
            self.assertIn(heading, self.text)


class NoFleetDataTest(unittest.TestCase):
    def test_no_ip_addresses(self):
        found = [
            rel for rel, text in text_files()
            if any(not m.startswith(("127.", "0.0.0.0")) for m in IPV4.findall(text))
        ]
        self.assertEqual(found, [], "no addresses in the repository (docs/brief.md)")

    def test_ip_pattern(self):
        self.assertTrue(IPV4.search("host " + ".".join(["10", "0", "0", "1"]) + " here"))
        self.assertFalse(IPV4.search("uv 0.12.21 and v5.0.3"))


class TailnetNameTest(unittest.TestCase):
    def test_placeholder_matches(self):
        self.assertEqual(TS_NET.findall("fleetpulse." + PLACEHOLDER + SUFFIX), [PLACEHOLDER])
        self.assertEqual(TS_NET.findall("host.example-name" + SUFFIX), ["example-name"])

    def test_no_tailnet_name_in_repository(self):
        found = []
        for rel, text in text_files():
            for label in TS_NET.findall(text):
                if label != PLACEHOLDER:
                    found.append(rel)
        self.assertEqual(found, [], "write <tailnet> instead of the tailnet's name")


class SecretFileTest(unittest.TestCase):
    def test_no_signing_or_push_material(self):
        found = [
            os.path.relpath(path, ROOT)
            for path in walk()
            if path.lower().endswith(SECRET_SUFFIXES)
        ]
        self.assertEqual(found, [], "signing and push material stays out of git")


if __name__ == "__main__":
    unittest.main()
