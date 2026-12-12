"""Tooltips after chrome_style.TOOLTIP_DELAY_MS in Steed's own widgets: the
application's style, unchanged but for that.
"""

from browser.look.chrome_style import TOOLTIP_DELAY_MS


def quick_tooltips(app):
    """Tooltips after TOOLTIP_DELAY_MS everywhere in Steed's own widgets: the
    application's style, unchanged but for that (once)."""
    from PyQt6.QtWidgets import QProxyStyle, QStyle, QStyleFactory

    if app is None or getattr(app.style(), "steed_quick_tips", False):
        return

    class QuickTips(QProxyStyle):
        steed_quick_tips = True

        def styleHint(self, hint, option=None, widget=None, returnData=None):
            if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
                return TOOLTIP_DELAY_MS
            return super().styleHint(hint, option, widget, returnData)

    base = QStyleFactory.create(app.style().name())
    style = QuickTips(base) if base is not None else QuickTips()
    app.setStyle(style)
    app._steed_style = style  # Kept alive with the application.
