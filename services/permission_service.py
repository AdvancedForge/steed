"""Resolve modern and legacy engine permissions using an injected decision."""

from PyQt6 import sip

from browser import webengine


class PermissionService:
    """Share request wiring and lifetime checks without choosing a UI or policy."""

    @staticmethod
    def connect_page(page, modern, legacy, desktop, *, modern_available=True):
        webengine.on_permission(page, modern, legacy, modern_available=modern_available)
        if hasattr(page, "desktopMediaRequested"):
            page.desktopMediaRequested.connect(desktop)

    @staticmethod
    def respond(permission, decide, closing):
        """decide(origin, feature, answer) returns True or False when it knows
        at once, or None and calls answer(allowed) later (a question the
        person answers in their own time). Either way the request is answered
        only while it is still valid and the window still open."""
        if closing() or not permission.isValid():
            return

        def answer(allowed):
            if closing() or not permission.isValid():
                return
            if allowed:
                permission.grant()
            else:
                permission.deny()

        allowed = decide(permission.origin(), permission.permissionType(), answer)
        if allowed is not None:
            answer(allowed)

    @staticmethod
    def respond_legacy(page, origin, feature, decide, closing):
        """The same for the engine's older requests, answered through the
        page that asked (never once it is gone)."""
        if closing() or sip.isdeleted(page):
            return

        def answer(allowed):
            if closing() or sip.isdeleted(page):
                return
            webengine.answer_legacy_permission(page, origin, feature, allowed)

        allowed = decide(origin, feature, answer)
        if allowed is not None:
            answer(allowed)

    @classmethod
    def deny_page(cls, page, closing):
        """Internal task pages have no permission grants yet."""

        def decide(origin, feature, answer):
            return False

        cls.connect_page(
            page,
            lambda permission: cls.respond(permission, decide, closing),
            lambda source, origin, feature: cls.respond_legacy(
                source, origin, feature, decide, closing
            ),
            lambda request: request.cancel(),
        )
        if hasattr(page, "fileSystemAccessRequested"):
            page.fileSystemAccessRequested.connect(lambda request: request.reject())

    @staticmethod
    def feature_name(feature):
        return {
            "MediaAudioCapture": "Microphone",
            "MediaVideoCapture": "Camera",
            "MediaAudioVideoCapture": "Microphone and camera",
            "DesktopVideoCapture": "Screen share",
            "DesktopAudioVideoCapture": "Screen share with audio",
            "Notifications": "Notifications",
            "Geolocation": "Location",
        }.get(feature.name, "Unknown")
