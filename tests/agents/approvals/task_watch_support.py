"""The watch page and the inspection fixture that tests of the watch window share."""

from agents.pages.page_inspection_support import PageInspectionFixture

HTML = """<html><title>Watch fixture</title><body style="height:3000px">
<a href="/next">Next page</a><input id="field" aria-label="Message" value="OLD_SECRET">
<input type="checkbox" aria-label="Confirm"><input type="password" aria-label="Password">
<form action="/submitted" method="post"><button>Send</button></form>
</body></html>"""


class TaskWatchFixture:
    """PageInspectionFixture, for a session the watch window shows."""

    setUpClass = classmethod(PageInspectionFixture.setUpClass.__func__)
    tearDownClass = classmethod(PageInspectionFixture.tearDownClass.__func__)
    setUp = PageInspectionFixture.setUp
    tearDown = PageInspectionFixture.tearDown
    session = PageInspectionFixture.session
    command = PageInspectionFixture.command
    request = PageInspectionFixture.request
    load = PageInspectionFixture.load
    inspect = PageInspectionFixture.inspect
    wait_for = PageInspectionFixture.wait_for
