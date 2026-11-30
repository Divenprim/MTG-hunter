"""Forge release checks are read-only, permission-aware and cacheable."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import start
from app import forge_update


def release(version: str = "2.0.17") -> str:
    name = "forge-installer-%s.tar.bz2" % version
    return json.dumps({
        "tag_name": "forge-" + version,
        "html_url": "https://github.com/Card-Forge/forge/releases/tag/forge-" + version,
        "published_at": "2026-12-01T00:00:00Z",
        "assets": [{
            "name": name,
            "browser_download_url": (
                "https://github.com/Card-Forge/forge/releases/download/forge-%s/%s"
                % (version, name)
            ),
            "size": 321,
        }],
    })


class TestForgeUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.data = os.path.join(self.tmp.name, "data")
        folder = os.path.join(self.root, "engines", "forge", "forge")
        os.makedirs(folder)
        with open(os.path.join(
            folder, "forge-gui-desktop-2.0.16-jar-with-dependencies.jar"
        ), "wb"):
            pass

    def tearDown(self):
        self.tmp.cleanup()

    def test_installed_version_comes_from_distribution_name(self):
        self.assertEqual(forge_update.installed_version(self.root), "2.0.16")

    def test_check_records_newer_official_release(self):
        got = forge_update.check(self.root, self.data, lambda _url: release())
        self.assertTrue(got["update_available"])
        self.assertEqual(got["latest_version"], "2.0.17")
        cached = forge_update.status(self.root, self.data)
        self.assertEqual(cached["current_version"], "2.0.16")
        self.assertTrue(cached["update_available"])

    def test_unofficial_asset_url_is_refused(self):
        payload = json.loads(release())
        payload["assets"][0]["browser_download_url"] = "https://example.org/forge.tar.bz2"
        with self.assertRaises(forge_update.ForgeUpdateError):
            forge_update.read_release(json.dumps(payload))

    def test_launcher_does_not_check_without_permission(self):
        with patch.object(start, "_settings_read", return_value={"update_check": "no"}), \
                patch.object(start.forge_update, "installed_version", return_value="2.0.16"), \
                patch.object(start, "_fetch", side_effect=AssertionError("network used")):
            start.check_forge_update()

    def test_launcher_checks_when_permission_exists(self):
        seen = []
        with patch.object(start, "ROOT", self.root), patch.object(start, "DATA", self.data), \
                patch.object(start, "_settings_read", return_value={"update_check": "yes"}), \
                patch.object(start, "_fetch", side_effect=lambda url: seen.append(url) or release()), \
                patch.object(start, "say"):
            start.check_forge_update()
        self.assertEqual(seen, [forge_update.RELEASES_URL])


if __name__ == "__main__":
    unittest.main(verbosity=2)
