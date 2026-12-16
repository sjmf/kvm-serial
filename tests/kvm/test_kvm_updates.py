#!/usr/bin/env python
"""
Test suite for the GUI side of the update check (#55): the first-launch prompt, the startup
check, the menu actions, handing results to the GUI thread, and the update notice.
Uses KVMTestBase for common mocking infrastructure. Fetching, the decision logic and the
notice text are tested without Qt in tests/utils/test_updates.py.
"""

import unittest
from typing import cast
from unittest.mock import MagicMock, patch

from test_kvm_base import KVMTestBase

# Placeholder for the running version: older than any release, and never publishable
CURRENT = "0.0.0+test"

RELEASE_JSON = {
    "tag_name": "v1.6.0",
    "html_url": "https://github.com/sjmf/kvm-serial/releases/tag/v1.6.0",
    "assets": [],
}


class TestStartupUpdateCheck(KVMTestBase):
    """The first-launch prompt, the saved choice, and the Options toggle."""

    def setUp(self):
        super().setUp()
        # KVMTestBase swaps these for mocks; cast so type checkers see MagicMock
        self.settings = cast(MagicMock, self.kvm_module.settings_util)
        self.QMessageBox = cast(MagicMock, self.kvm_module.QMessageBox)

    def _app(self, saved):
        """An app with the given saved [Updates] section, and the network check mocked."""
        self.settings.load_settings.return_value = saved
        app = self.create_kvm_app()
        check = MagicMock()
        app._check_for_updates = check
        return app, check

    def test_first_launch_yes_saves_and_checks(self):
        app, check = self._app({})
        self.QMessageBox.question.return_value = self.QMessageBox.Yes
        app._startup_update_check()

        self.QMessageBox.question.assert_called_once()
        self.assertTrue(app.check_updates_var)
        self.settings.save_settings.assert_called_once_with(
            app.CONFIG_FILE, "Updates", {"check_on_startup": "True"}
        )
        check.assert_called_once_with(manual=False)

    def test_first_launch_no_saves_and_does_not_check(self):
        app, check = self._app({})
        self.QMessageBox.question.return_value = self.QMessageBox.No
        app._startup_update_check()

        self.assertFalse(app.check_updates_var)
        self.settings.save_settings.assert_called_once_with(
            app.CONFIG_FILE, "Updates", {"check_on_startup": "False"}
        )
        check.assert_not_called()

    def test_saved_yes_checks_without_asking(self):
        app, check = self._app({"check_on_startup": "True"})
        app._startup_update_check()

        self.QMessageBox.question.assert_not_called()
        self.settings.save_settings.assert_not_called()
        self.assertTrue(app.check_updates_var)
        cast(MagicMock, app.check_updates_action).setChecked.assert_called_with(True)
        check.assert_called_once_with(manual=False)

    def test_saved_no_does_not_check_or_ask(self):
        app, check = self._app({"check_on_startup": "False"})
        app._startup_update_check()

        self.QMessageBox.question.assert_not_called()
        self.assertFalse(app.check_updates_var)
        check.assert_not_called()

    def test_toggle_flips_and_saves(self):
        app, check = self._app({})
        app.check_updates_var = False
        app._toggle_check_updates()
        self.assertTrue(app.check_updates_var)
        app._toggle_check_updates()
        self.assertFalse(app.check_updates_var)
        self.assertEqual(
            [c.args[2] for c in self.settings.save_settings.call_args_list],
            [{"check_on_startup": "True"}, {"check_on_startup": "False"}],
        )

    def test_unwritable_settings_keeps_choice_for_this_session(self):
        app, check = self._app({})
        self.settings.save_settings.side_effect = PermissionError("read-only")
        with self.assertLogs(level="WARNING"):
            app._set_check_updates(True)
        self.assertTrue(app.check_updates_var)


class TestCheckForUpdates(KVMTestBase):
    """Starting a check, and handing its result to the GUI thread through the signals."""

    def test_one_check_at_a_time(self):
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.check_in_background") as mock_check:
            mock_check.return_value.is_alive.return_value = True
            app._check_for_updates(manual=True)
            app._check_for_updates(manual=True)  # Still running: no second check
        mock_check.assert_called_once()

    def test_starts_again_after_previous_check_finished(self):
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.check_in_background") as mock_check:
            mock_check.return_value.is_alive.return_value = False
            app._check_for_updates(manual=False)
            app._check_for_updates(manual=True)
        self.assertEqual(mock_check.call_count, 2)

    def test_manual_request_during_startup_check_reported_once(self):
        # Clicking Check for Updates while the startup check runs reports that check's result
        app = self.create_kvm_app()
        QMessageBox = cast(MagicMock, self.kvm_module.QMessageBox)
        with patch("kvm_serial.kvm.check_in_background") as mock_check:
            mock_check.return_value.is_alive.return_value = True
            app._check_for_updates(manual=False)  # Startup check
            app._check_for_updates(manual=True)  # Menu, while it's still running
        mock_check.assert_called_once()

        with self.assertLogs(level="WARNING"):
            app._on_update_failed("timed out", manual=False)
        QMessageBox.warning.assert_called_once()

        # The pending request is used up: a later startup-style result stays silent
        with self.assertLogs(level="WARNING"):
            app._on_update_failed("timed out", manual=False)
        QMessageBox.warning.assert_called_once()

    def test_manual_request_during_check_applies_to_fetched_result(self):
        app = self.create_kvm_app()
        app._update_manual_pending = True
        with (
            patch("kvm_serial.kvm.get_version", return_value="1.6.0"),
            patch("kvm_serial.kvm.no_update_message", return_value=("Up to date", False)),
        ):
            app._on_update_fetched(RELEASE_JSON, manual=False)
        cast(MagicMock, self.kvm_module.QMessageBox).information.assert_called_once()
        self.assertFalse(app._update_manual_pending)

    def test_callbacks_emit_signals_with_manual_flag(self):
        app = self.create_kvm_app()
        app._update_signals = MagicMock()
        with (
            patch("kvm_serial.kvm.get_version", return_value=CURRENT),
            patch("kvm_serial.kvm.check_in_background") as mock_check,
        ):
            app._check_for_updates(manual=True)

        self.assertEqual(mock_check.call_args.args, (CURRENT,))
        callbacks = mock_check.call_args.kwargs
        callbacks["on_result"](RELEASE_JSON)
        callbacks["on_error"]("timed out")
        app._update_signals.finished.emit.assert_called_once_with(RELEASE_JSON, True)
        app._update_signals.failed.emit.assert_called_once_with("timed out", True)


class TestUpdateCheckResult(KVMTestBase):
    """What each outcome shows, for the startup and manual checks."""

    def setUp(self):
        super().setUp()
        self.QMessageBox = cast(MagicMock, self.kvm_module.QMessageBox)
        self.version = patch("kvm_serial.kvm.get_version", return_value=CURRENT)
        self.version.start()

    def tearDown(self):
        self.version.stop()
        super().tearDown()

    def test_failure_reported_only_when_manual(self):
        app = self.create_kvm_app()
        with self.assertLogs(level="WARNING"):
            app._on_update_failed("timed out", manual=False)
        self.QMessageBox.warning.assert_not_called()

        with self.assertLogs(level="WARNING"):
            app._on_update_failed("timed out", manual=True)
        self.QMessageBox.warning.assert_called_once()
        self.assertIn("timed out", self.QMessageBox.warning.call_args.args[2])

    def test_newer_release_shows_notice(self):
        app = self.create_kvm_app()
        with patch.object(app, "_show_update_notice") as mock_notice:
            app._on_update_fetched(RELEASE_JSON, manual=False)
        update, current = mock_notice.call_args.args
        self.assertEqual(update.latest_version, "v1.6.0")
        self.assertEqual(current, CURRENT)

    def test_no_update_is_silent_at_startup(self):
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.get_version", return_value="1.6.0"):
            app._on_update_fetched(RELEASE_JSON, manual=False)
        self.QMessageBox.information.assert_not_called()
        self.QMessageBox.warning.assert_not_called()

    def test_no_update_reported_when_manual(self):
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.no_update_message", return_value=("Up to date", False)):
            app._on_update_fetched({"message": "Not Found"}, manual=True)
        self.QMessageBox.information.assert_called_once_with(app, "Check for Updates", "Up to date")
        self.QMessageBox.warning.assert_not_called()

    def test_problem_reported_as_warning_when_manual(self):
        app = self.create_kvm_app()
        with patch("kvm_serial.kvm.no_update_message", return_value=("Unreadable", True)):
            app._on_update_fetched({"message": "Not Found"}, manual=True)
        self.QMessageBox.warning.assert_called_once_with(app, "Check for Updates", "Unreadable")
        self.QMessageBox.information.assert_not_called()


class TestUpdateNotice(KVMTestBase):
    """The non-modal notice. Its text is tested in tests/utils/test_updates.py."""

    def test_notice_is_non_modal_rich_text(self):
        app = self.create_kvm_app()
        update = MagicMock()
        with patch("kvm_serial.kvm.notice_html", return_value="<p>notice</p>") as mock_html:
            app._show_update_notice(update, CURRENT)

        mock_html.assert_called_once_with(update, CURRENT)
        notice = cast(MagicMock, self.kvm_module.QMessageBox).return_value
        notice.setText.assert_called_once_with("<p>notice</p>")
        notice.setTextFormat.assert_called_once_with(self.kvm_module.Qt.TextFormat.RichText)
        notice.setWindowModality.assert_called_once_with(self.kvm_module.Qt.WindowModality.NonModal)
        notice.show.assert_called_once()
        notice.raise_.assert_called_once()
        self.assertIs(app._update_notice, notice)

    def test_repeated_results_reuse_one_notice(self):
        # A later check updates the open notice and raises it, rather than adding a window
        app = self.create_kvm_app()
        QMessageBox = cast(MagicMock, self.kvm_module.QMessageBox)
        with patch("kvm_serial.kvm.notice_html", side_effect=["<p>first</p>", "<p>second</p>"]):
            app._show_update_notice(MagicMock(), CURRENT)
            app._show_update_notice(MagicMock(), CURRENT)

        QMessageBox.assert_called_once_with(app)
        notice = QMessageBox.return_value
        self.assertEqual(
            [c.args[0] for c in notice.setText.call_args_list], ["<p>first</p>", "<p>second</p>"]
        )
        self.assertEqual(notice.show.call_count, 2)
        self.assertEqual(notice.raise_.call_count, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
