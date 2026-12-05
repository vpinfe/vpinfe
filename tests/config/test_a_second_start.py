"""Protects: (d) starting VPinFE again while it runs opens what was asked and ends quietly, but
only for this install; anything else on the port is left to the port check.
"""

from __future__ import annotations

import contextlib
import io
import unittest
from configparser import ConfigParser
from unittest import mock

import requests

from common.config.config_access import NetworkConfig
from common.devices import second_start, startup

MINE = "install-mine"


def _discovery(install_id: str = MINE, name: str = "VPinFE") -> dict:
    return {"name": name, "install_id": install_id}


class SecondStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.network = NetworkConfig.from_config(ConfigParser())
        self.enterContext(mock.patch.object(
            second_start.install_identity, "install_id", return_value=MINE))
        self.held = self.enterContext(mock.patch.object(
            second_start.port_check, "problems", return_value=["held"]))
        self.answers: dict[str, object] = {}
        self.enterContext(mock.patch.object(second_start, "_get", side_effect=self._get))
        self.posted = self.enterContext(mock.patch.object(
            second_start.http_client, "post_json", return_value={"performed": True}))
        self.link = self.enterContext(mock.patch.object(
            second_start.browser_opener, "open_link", return_value=True))
        self.chosen = self.enterContext(mock.patch.object(
            second_start.startup, "start", return_value=startup.FRONTEND))

    def _get(self, url: str) -> object:
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise requests.ConnectionError(url)

    def hand_over(self) -> tuple[bool, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            result = second_start.hand_over(self.network, ConfigParser())
        return result, said.getvalue()

    def running(self, *, frontend_available: bool = True, install_id: str = MINE) -> None:
        self.answers["/api/v1/"] = _discovery(install_id)
        self.answers["/api/v1/actions"] = {"actions": [
            {"scope": "frontend", "action": "start", "available": frontend_available}]}

    def test_a_free_port_is_not_a_second_start(self) -> None:
        self.held.return_value = []
        self.running()
        self.assertEqual(self.hand_over(), (False, ""))
        self.posted.assert_not_called()

    def test_this_install_is_asked_to_open_the_frontend(self) -> None:
        self.running()
        result, said = self.hand_over()
        self.assertTrue(result)
        self.assertIn("Opening the frontend", said)
        self.assertEqual(self.posted.call_args.args[1],
                         {"scope": "frontend", "action": "start",
                          "reason": "VPinFE was started again"})

    def test_a_frontend_that_is_already_open_is_left_alone(self) -> None:
        self.running(frontend_available=False)
        result, said = self.hand_over()
        self.assertTrue(result)
        self.assertEqual(said.strip(), "VPinFE is already running.")
        self.posted.assert_not_called()

    def test_a_running_copy_that_declines_is_not_reported_as_opening(self) -> None:
        self.running()
        self.posted.return_value = {"performed": False}
        result, said = self.hand_over()
        self.assertTrue(result)
        self.assertEqual(said.strip(), "VPinFE is already running.")

    def test_the_manager_choice_opens_the_browser_here(self) -> None:
        self.running()
        self.chosen.return_value = startup.MANAGER
        result, said = self.hand_over()
        self.assertTrue(result)
        self.assertIn("Opening the Manager", said)
        self.link.assert_called_once_with(f"http://localhost:{self.network.http_port}/")
        self.posted.assert_not_called()

    def test_running_in_the_background_still_opens_the_manager(self) -> None:
        self.running()
        self.chosen.return_value = startup.BACKGROUND
        self.assertTrue(self.hand_over()[0])
        self.link.assert_called_once()

    def test_a_device_that_cannot_open_a_link_only_says_it_is_running(self) -> None:
        self.running()
        self.chosen.return_value = startup.MANAGER
        self.link.return_value = False
        result, said = self.hand_over()
        self.assertTrue(result)
        self.assertEqual(said.strip(), "VPinFE is already running.")

    def test_another_install_on_the_port_is_not_handed_to(self) -> None:
        self.running(install_id="install-someone-else")
        self.assertEqual(self.hand_over(), (False, ""))
        self.posted.assert_not_called()

    def test_something_that_is_not_vpinfe_is_not_handed_to(self) -> None:
        self.answers["/api/v1/"] = _discovery(name="something else")
        self.assertEqual(self.hand_over(), (False, ""))

    def test_a_port_nothing_answers_on_is_left_to_the_port_check(self) -> None:
        self.assertEqual(self.hand_over(), (False, ""))

    def test_an_install_with_no_identity_yet_is_never_matched(self) -> None:
        self.running(install_id="")
        with mock.patch.object(second_start.install_identity, "install_id", return_value=""):
            self.assertEqual(self.hand_over(), (False, ""))


if __name__ == "__main__":
    unittest.main()
