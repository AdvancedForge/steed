"""Exact website permissions, separate from agent authority and private state."""

import json
from pathlib import Path
from uuid import uuid4

from browser.agents.tasks.task_policy import origin_url
from browser.utils import save_json

FEATURES = {
    "MediaAudioCapture": ("Microphone", "Use your microphone."),
    "MediaVideoCapture": ("Camera", "Use your camera."),
    "MediaAudioVideoCapture": (
        "Microphone and camera",
        "Use your microphone and camera.",
    ),
    "DesktopVideoCapture": ("Screen sharing", "Share a screen or window you select."),
    "DesktopAudioVideoCapture": (
        "Screen sharing with audio",
        "Share a screen or window you select, with audio.",
    ),
    "Notifications": ("Notifications", "Show desktop notifications."),
    "Geolocation": ("Location", "Read your location."),
    "MouseLock": ("Mouse lock", "Capture the mouse pointer until you release it."),
    "ClipboardReadWrite": ("Clipboard", "Read and write your clipboard."),
    "LocalFontsAccess": ("Local fonts", "Read information about installed fonts."),
}
# What a site asks for, in the words of "example.org wants to …".
ASKS = {
    "MediaAudioCapture": "Use your microphone",
    "MediaVideoCapture": "Use your camera",
    "MediaAudioVideoCapture": "Use your microphone and camera",
    "DesktopVideoCapture": "Share your screen",
    "DesktopAudioVideoCapture": "Share your screen and its sound",
    "Notifications": "Show notifications",
    "Geolocation": "Know your location",
    "MouseLock": "Hide and lock your mouse pointer",
    "ClipboardReadWrite": "See text and images you copy",
    "LocalFontsAccess": "Use the fonts on your computer",
}
# A saved choice allows the site, or blocks it (it is not asked again).
DECISIONS = ("allow", "block")


class SitePermissions:
    """Save before granting; private choices never enter the persistent file."""

    def __init__(self, path):
        self.path = Path(path)
        self.private_rules = []

    def rules(self):
        try:
            if self.path.stat().st_size > 262144:
                raise ValueError("Website permission file is too large")
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return list(self.private_rules)
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("rules"), list)
            or len(data["rules"]) > 200
        ):
            raise ValueError("Invalid website permission file")
        for rule in data["rules"]:
            self._validate(rule)
        return data["rules"] + list(self.private_rules)

    @staticmethod
    def _validate(rule):
        fields = {"id", "origin", "feature", "mode", "key", "profile", "private"}
        if (
            not isinstance(rule, dict)
            or set(rule) not in (fields, fields | {"decision"})
            or rule.get("decision", "allow") not in DECISIONS
            or any(
                not isinstance(rule[field], str) for field in rule if field != "private"
            )
            or len(rule["id"]) != 32
            or rule["feature"] not in FEATURES
            or rule["mode"] not in ("global", "profile")
            or rule["private"] is not False
            or (rule["mode"] == "profile" and len(rule["key"]) != 32)
        ):
            raise ValueError("Invalid website permission rule")
        if origin_url(rule["origin"]) != rule["origin"]:
            raise ValueError("Invalid website permission origin")

    def allowed(self, origin, feature, *, key, private=False):
        """Allowed by a saved choice (and not blocked by one)."""
        decisions = self._decisions(origin, feature, key=key, private=private)
        return "allow" in decisions and "block" not in decisions

    def blocked(self, origin, feature, *, key, private=False):
        """Blocked by a saved choice: the site is not asked again."""
        return "block" in self._decisions(origin, feature, key=key, private=private)

    def _decisions(self, origin, feature, *, key, private):
        origin = origin_url(origin)
        return {
            rule.get("decision", "allow")
            for rule in self.rules()
            if rule["origin"] == origin
            and rule["feature"] == feature
            and rule["private"] == private
            and (rule["key"] == key or (rule["mode"] == "global" and not private))
        }

    def remember(
        self, origin, feature, mode, *, key, profile, private=False, decision="allow"
    ):
        if (
            mode not in ("global", "profile")
            or feature not in FEATURES
            or not key
            or decision not in DECISIONS
        ):
            raise ValueError("Invalid website permission choice")
        rule = {
            "id": uuid4().hex,
            "origin": origin_url(origin),
            "feature": feature,
            "mode": mode,
            "key": key,
            "profile": profile,
            "private": bool(private),
        }
        if decision == "block":
            rule["decision"] = "block"
        rules = self.rules()
        if len(rules) >= 200:
            raise ValueError("Remove an old website permission before saving another")

        # A new choice replaces this profile's earlier one for the same site
        # and capability (allowed or blocked), instead of accumulating.
        def matching(item):
            return (
                item["origin"] == rule["origin"]
                and item["feature"] == feature
                and item["private"] == private
                and (
                    item["key"] == key
                    or (mode == "global" and item["mode"] == "global" and not private)
                )
            )

        rules = [item for item in rules if not matching(item)] + [rule]
        if private:
            self.private_rules = [item for item in rules if item["private"]]
        else:
            self._validate(rule)
            save_json(
                self.path,
                {"version": 1, "rules": [r for r in rules if not r["private"]]},
            )
        return rule

    def forget(self, rule_id):
        rules = [rule for rule in self.rules() if rule["id"] != rule_id]
        if any(rule["id"] == rule_id for rule in self.private_rules):
            self.private_rules = [r for r in rules if r["private"]]
        else:
            save_json(
                self.path,
                {"version": 1, "rules": [r for r in rules if not r["private"]]},
            )


def configure_permission_policy(profile):
    """Steed owns remembered choices; native persistence must not bypass its UI."""
    policy = getattr(type(profile), "PersistentPermissionsPolicy", None)
    if policy is not None:
        profile.setPersistentPermissionsPolicy(policy.AskEveryTime)
