"""Permission regressions for both old and new Qt WebEngine APIs."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage

from browser.profiles.permission_service import PermissionService
from browser.webengine import Permission as QWebEnginePermission
from browser.window.browser_window import BrowserWindow


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.window = Mock(spec=BrowserWindow)
        self.window._closing = False
        self.origin = QUrl("https://example.org")

    def test_legacy_signal_replies_to_requesting_page(self):
        page = SimpleNamespace(
            featurePermissionRequested=Mock(),
            fullScreenRequested=Mock(),
        )
        with patch("browser.webengine.MODERN_PERMISSIONS", False):
            BrowserWindow._connect_page_signals(self.window, page)
        callback = page.featurePermissionRequested.connect.call_args.args[0]
        feature = QWebEnginePage.Feature.MediaAudioCapture
        callback(self.origin, feature)
        self.window._on_feature_permission_requested.assert_called_once_with(
            page, self.origin, feature
        )
        page.fullScreenRequested.connect.assert_called_once()

    @unittest.skipIf(QWebEnginePermission is None, "Requires Qt 6.8 permissions")
    def test_modern_signal_keeps_request_api_and_media_picker(self):
        page = Mock()
        BrowserWindow._connect_page_signals(self.window, page)
        callback = page.permissionRequested.connect.call_args.args[0]
        permission = Mock()
        callback(permission)
        self.window._on_permission_requested.assert_called_once_with(permission, page)
        page.featurePermissionRequested.connect.assert_not_called()
        page.desktopMediaRequested.connect.assert_called_once_with(
            self.window._on_desktop_media_requested
        )

    def test_legacy_acceptance_and_denial_use_origin_and_feature(self):
        page = Mock()
        feature = QWebEnginePage.Feature.MediaVideoCapture
        for allowed, policy in (
            (True, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser),
            (False, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser),
        ):
            with self.subTest(allowed=allowed):
                page.reset_mock()
                self.window._ask_permission.return_value = allowed
                with patch(
                    "browser.window.browser_window.sip.isdeleted", return_value=False
                ):
                    BrowserWindow._resolve_feature_permission(
                        self.window, page, self.origin, feature
                    )
                page.setFeaturePermission.assert_called_once_with(
                    self.origin, feature, policy
                )

    def test_modern_acceptance_and_denial_use_request_object(self):
        for allowed in (True, False):
            with self.subTest(allowed=allowed):
                permission = Mock()
                self.window._ask_permission.return_value = allowed
                BrowserWindow._resolve_permission(self.window, permission)
                self.assertEqual(permission.grant.call_count, int(allowed))
                self.assertEqual(permission.deny.call_count, int(not allowed))

    def test_invalid_request_is_ignored(self):
        permission = Mock()
        permission.isValid.return_value = False
        BrowserWindow._resolve_permission(self.window, permission)
        self.window._ask_permission.assert_not_called()
        permission.grant.assert_not_called()
        permission.deny.assert_not_called()

    def test_request_invalidated_during_prompt_receives_no_response(self):
        permission = Mock()
        permission.isValid.side_effect = [True, False]
        BrowserWindow._resolve_permission(self.window, permission)
        self.window._ask_permission.assert_called_once()
        permission.grant.assert_not_called()
        permission.deny.assert_not_called()

    def test_an_answer_given_later_grants_or_denies_while_still_asked(self):
        later = []

        def decide(origin, feature, answer):
            later.append(answer)
            return None  # Asked: the answer comes later.

        for allowed in (True, False):
            permission = Mock()
            later.clear()
            PermissionService.respond(permission, decide, lambda: False)
            permission.grant.assert_not_called()
            permission.deny.assert_not_called()
            later[0](allowed)
            self.assertEqual(permission.grant.call_count, int(allowed))
            self.assertEqual(permission.deny.call_count, int(not allowed))
        # A request no longer valid by then gets no answer.
        permission = Mock()
        PermissionService.respond(permission, decide, lambda: False)
        permission.isValid.return_value = False
        later[-1](True)
        permission.grant.assert_not_called()
        # Nor a page that has gone (the older requests).
        page = Mock()
        with patch(
            "browser.profiles.permission_service.sip.isdeleted", return_value=False
        ):
            PermissionService.respond_legacy(
                page, self.origin, QWebEnginePage.Feature.Geolocation, decide, bool
            )
        with patch(
            "browser.profiles.permission_service.sip.isdeleted", return_value=True
        ):
            later[-1](True)
        page.setFeaturePermission.assert_not_called()
        with patch(
            "browser.profiles.permission_service.sip.isdeleted", return_value=False
        ):
            later[-1](True)
        page.setFeaturePermission.assert_called_once()

    def test_task_policy_denies_permission_and_capture_requests(self):
        page = Mock()
        PermissionService.deny_page(page, lambda: False)
        permission = Mock()
        page.permissionRequested.connect.call_args.args[0](permission)
        permission.deny.assert_called_once()
        permission.grant.assert_not_called()
        desktop = Mock()
        page.desktopMediaRequested.connect.call_args.args[0](desktop)
        desktop.cancel.assert_called_once()
        filesystem = Mock()
        page.fileSystemAccessRequested.connect.call_args.args[0](filesystem)
        filesystem.reject.assert_called_once()

    def test_shutdown_during_prompt_receives_no_response(self):
        permission = Mock()

        def decide(*args):
            self.window._closing = True
            return True

        self.window._ask_permission.side_effect = decide
        BrowserWindow._resolve_permission(self.window, permission)
        permission.grant.assert_not_called()
        permission.deny.assert_not_called()

    def test_page_deleted_during_prompt_receives_no_response(self):
        page = Mock()
        with patch(
            "browser.window.browser_window.sip.isdeleted", side_effect=[False, True]
        ):
            BrowserWindow._resolve_feature_permission(
                self.window, page, self.origin, QWebEnginePage.Feature.Notifications
            )
        page.setFeaturePermission.assert_not_called()

    def test_prompt_names_both_enum_types_and_defaults_to_no(self):
        self.window.profile_manager = Mock()
        self.window.address_bar = Mock()  # The question opens under it.
        self.window.profile_manager.registry.site_permission_context.return_value = {
            "key": "a" * 32,
            "profile": "work",
            "private": False,
        }
        self.window.permission_bubbles = Mock()
        types = [QWebEnginePage.Feature]
        if QWebEnginePermission is not None:
            types.append(QWebEnginePermission.PermissionType)
        for enum_type in types:
            with self.subTest(enum_type=enum_type):
                store = self.window.profile_manager.registry.site_permissions
                self.window.permission_bubbles.reset_mock()
                answers = []
                with (
                    patch.object(store, "allowed", return_value=False),
                    patch.object(store, "blocked", return_value=False),
                ):
                    asked = BrowserWindow._ask_permission(
                        self.window,
                        self.origin,
                        enum_type.MediaAudioCapture,
                        None,
                        answers.append,
                    )
                    # Nobody to tell later: refused without a question.
                    refused = BrowserWindow._ask_permission(
                        self.window, self.origin, enum_type.MediaAudioCapture
                    )
                # Asked in a bubble; nothing is allowed until you answer.
                self.assertIsNone(asked)
                self.assertFalse(refused)
                self.assertEqual(answers, [])
                question = self.window.permission_bubbles.ask
                question.assert_called_once()
                self.assertEqual(
                    question.call_args.args[:2], (self.origin, "MediaAudioCapture")
                )


if __name__ == "__main__":
    unittest.main()
