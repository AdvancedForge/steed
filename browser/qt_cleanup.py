"""Destroy Steed's leftover Qt objects before the application object goes.

When the QApplication is deleted (at quit, or when Python finalizes), PyQt
walks its table of every wrapped object and destroys the parentless ones that
Python owns. Destroying a window or a service runs Python code (signals,
reimplemented methods) that wraps new objects; when that grows the table in the
middle of the walk, PyQt reads freed memory and Steed crashes on its way out,
after everything was saved. Destroying them here first, while nothing walks
the table, leaves PyQt nothing to do.
"""

import gc
import sys

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject


def _leftovers(app):
    found = []
    for item in gc.get_objects():
        try:
            if (
                isinstance(item, QObject)
                and item is not app
                and not sip.isdeleted(item)
                and sip.ispyowned(item)
                and item.parent() is None
                # A profile kept for the life of Steed goes last, below.
                and getattr(item, "steed_lasting", None) is None
            ):
                found.append(item)
        except RuntimeError:
            continue  # Its C++ object went while looking.
    return found


def release_leftovers(app=None):
    """Delete parentless Qt objects Python owns: windows first, then the rest,
    then the engine profiles kept for the life of Steed (webengine's
    lasting profiles, such as the one Steed's own pages share), once no page
    is left on them."""
    app = app or QCoreApplication.instance()
    if app is None:
        return
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    for _ in range(3):  # Deleting one can leave others parentless.
        found = _leftovers(app)
        if not found:
            break
        found.sort(key=lambda item: not item.isWidgetType())
        for item in found:
            if not sip.isdeleted(item):
                sip.delete(item)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    webengine = sys.modules.get("browser.webengine")
    if webengine is not None:
        webengine.release_lasting_profiles()
    gc.collect()


def finish(app=None):
    """At quit: release_leftovers, then delete the application while Python
    is whole. Its going stops the web engine and its threads, so none of them
    calls into Python once the interpreter has started shutting down (the IO
    thread calls the cookie filters: webengine.COOKIE_FILTERS); left to
    Python's own end, the application went in the middle of it."""
    app = app or QCoreApplication.instance()
    if app is None or sip.isdeleted(app):
        return
    release_leftovers(app)
    if sip.ispyowned(app):
        sip.delete(app)
