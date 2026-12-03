#!/usr/bin/env python3
"""Tests for releases.py that need neither the network nor the Android SDK."""

import unittest
from pathlib import Path
from unittest import mock

import releases


def release(tag, *, draft=False, prerelease=False, asset=releases.ASSET, state="uploaded", ident=1):
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "assets": [{"name": asset, "state": state, "id": ident, "updated_at": "2026-12-03T00:00:00Z"}],
    }


def tags(selected):
    return [tag for tag, _ in selected]


class Select(unittest.TestCase):
    def test_takes_the_three_newest_by_version_not_by_listing_order(self):
        listing = [release(t) for t in ("v0.2.9", "v0.2.11", "v0.2.8", "v0.2.10")]
        self.assertEqual(tags(releases.select(listing)), ["v0.2.11", "v0.2.10", "v0.2.9"])

    def test_passes_over_releases_signed_with_the_earlier_key(self):
        listing = [release(t) for t in ("v0.2.4", "v0.2.3", "v0.1.4")]
        self.assertEqual(tags(releases.select(listing)), ["v0.2.4"])

    def test_passes_over_what_is_not_a_published_release_with_the_apk(self):
        listing = [
            release("v0.3.0", draft=True),
            release("v0.3.1", prerelease=True),
            release("beta-5"),
            release("v0.3.2-rc1"),
            release("v0.3.3", asset="axon-server.deb"),
            release("v0.3.4", state="starter"),
            release("v0.3.5"),
        ]
        self.assertEqual(tags(releases.select(listing)), ["v0.3.5"])


class Changed(unittest.TestCase):
    def setUp(self):
        self.selected = releases.select([release("v0.2.5", ident=7)])
        self.record = releases.listed(self.selected)

    def test_the_same_releases_are_not_a_change(self):
        self.assertFalse(releases.changed(self.selected, self.record))

    def test_nothing_published_yet_is_a_change(self):
        self.assertTrue(releases.changed(self.selected, []))

    def test_a_replaced_file_is_a_change(self):
        again = releases.select([release("v0.2.5", ident=8)])
        self.assertTrue(releases.changed(again, self.record))


class Parsing(unittest.TestCase):
    def test_signers_ignores_a_source_stamp(self):
        output = (
            f"Signer #1 certificate SHA-256 digest: {'a' * 64}\n"
            f"Source Stamp Signer certificate SHA-256 digest: {'b' * 64}\n"
        )
        self.assertEqual(releases.signers(output), {"a" * 64})

    def test_a_second_signer_is_seen(self):
        output = (
            f"Signer (minSdkVersion=24) certificate SHA-256 digest: {'a' * 64}\n"
            f"V3.1 Signer certificate SHA-256 digest: {'c' * 64}\n"
        )
        self.assertEqual(releases.signers(output), {"a" * 64, "c" * 64})


class Inspect(unittest.TestCase):
    def inspect(self, cert=releases.CERT_SHA256, package=releases.PACKAGE, name="0.2.5"):
        def run(tool, *_):
            if tool == "apksigner":
                return f"Signer #1 certificate SHA-256 digest: {cert}\n"
            return f"package: name='{package}' versionCode='2005' versionName='{name}'\n"

        with mock.patch.object(releases, "build_tool", lambda n: n), mock.patch.object(releases, "run", run):
            return releases.inspect(Path("x.apk"), "v0.2.5")

    def test_accepts_the_release(self):
        self.assertEqual(self.inspect(), 2005)

    def test_refuses_another_key(self):
        with self.assertRaisesRegex(releases.Refused, "signed by"):
            self.inspect(cert="0" * 64)

    def test_refuses_another_package(self):
        with self.assertRaisesRegex(releases.Refused, "package is"):
            self.inspect(package="org.example")

    def test_refuses_a_file_from_another_version(self):
        with self.assertRaisesRegex(releases.Refused, "the APK is version"):
            self.inspect(name="0.2.4")


class Index(unittest.TestCase):
    def index(self, *hashes):
        versions = {h: {"file": {"sha256": h}} for h in hashes}
        return {"packages": {releases.PACKAGE: {"versions": versions}}}

    def test_accepts_exactly_the_record(self):
        releases.check_index(self.index("a", "b"), [{"sha256": "a"}, {"sha256": "b"}])

    def test_refuses_an_apk_fdroid_left_out(self):
        with self.assertRaises(releases.Refused):
            releases.check_index(self.index("a"), [{"sha256": "a"}, {"sha256": "b"}])


if __name__ == "__main__":
    unittest.main()
