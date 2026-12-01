"""Forge's installer only acts on the local Windows application."""

import unittest
from unittest.mock import patch

from fastapi import HTTPException, Request

from app import main
from app.forge_install import ForgeInstaller


def request(host="127.0.0.1:8765", client="127.0.0.1", origin="http://127.0.0.1:8765"):
    return Request({
        "type": "http", "path": "/api/simulation/forge/install",
        "scheme": "http", "client": (client, 12345),
        "headers": [(b"host", host.encode()), (b"origin", origin.encode())],
    })


class TestForgeInstaller(unittest.TestCase):
    def test_denies_lan_and_wrong_origin_without_running_process(self):
        for req in (
            request(client="192.168.0.5"), request(host="other.test"),
            request(origin="https://other.test"), request(origin=""),
        ):
            with self.subTest(req=req), self.assertRaises(HTTPException) as error:
                main.simulation_forge_install_start(req)
            self.assertEqual(error.exception.status_code, 403)

    def test_local_request_starts_the_installer(self):
        with patch.object(main._forge_installer, "supported", return_value=True), \
                patch.object(main._forge_installer, "start", return_value={"status": "running"}) as start:
            answer = main.simulation_forge_install_start(request())
        self.assertEqual(answer, {"supported": True, "status": "running"})
        start.assert_called_once_with()

    def test_repeated_click_uses_same_job_and_requests_repair_for_partial_pack(self):
        installer = ForgeInstaller(".", lambda: {"available": False, "pack_present": True})
        with patch("app.forge_install.threading.Thread") as thread:
            self.assertEqual(installer.start()["status"], "running")
            self.assertEqual(installer.start()["status"], "running")
        thread.assert_called_once()
        self.assertEqual(thread.call_args.kwargs["args"], (True,))

    def test_existing_ready_engine_is_left_in_place(self):
        installer = ForgeInstaller(".", lambda: {"available": True, "pack_present": True})
        with patch("app.forge_install.threading.Thread") as thread:
            self.assertEqual(installer.start()["status"], "done")
        thread.assert_not_called()
