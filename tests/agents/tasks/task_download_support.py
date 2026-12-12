"""Task pages that start downloads, for tests of task downloads and uploads."""

from pathlib import Path

from agents.pages.page_inspection_support import PageInspectionFixture


class TaskDownloadFixture:
    """PageInspectionFixture, with a task page that starts a download."""

    setUpClass = classmethod(PageInspectionFixture.setUpClass.__func__)
    tearDownClass = classmethod(PageInspectionFixture.tearDownClass.__func__)
    setUp = PageInspectionFixture.setUp
    tearDown = PageInspectionFixture.tearDown
    command = PageInspectionFixture.command
    request = PageInspectionFixture.request
    inspect = PageInspectionFixture.inspect
    wait_for = PageInspectionFixture.wait_for

    def load(self, session, page, html):
        type(self).page_fixtures["/inspection"] = html.encode()
        self.command(
            "session.navigate",
            task_id=self.service._sessions[session],
            session_id=session,
            url=self.origin + "/inspection",
        )
        self.wait_for(
            lambda: (
                self.service.backend.inspect(session).load_success is True
                and page.url().toString() == self.origin + "/inspection"
            )
        )

    def opened(self, *, actions=None, size=100000, link="/download", profile="private"):
        self.target = Path(self.directory.name) / "result.bin"
        task = self.command("task.create", objective="Download synthetic fixture")
        scope = {
            "actions": actions or ["navigate", "inspect", "read", "download"],
            "download_destinations": [str(self.target)],
            "max_download_bytes": size,
            "origins": [self.origin],
            "allow_private_network": True,
            "max_operations": 100,
            "profile": profile,
        }
        grant = self.command("grant.request", task_id=task.task_id, scope=scope)
        self.service.approve_grant(task.task_id, grant.grant_id)
        session = self.command(
            "session.open", task_id=task.task_id, profile=profile
        ).session_id
        page = self.service.backend._sessions[session].page
        self.load(session, page, f'<a href="{link}">Download fixture</a>')
        return task.task_id, grant.grant_id, session, page

    def start(self, task, session, destination=None):
        snapshot = self.inspect(task, session)
        target = snapshot.frames[0].targets[0]
        return self.command(
            "page.download",
            task_id=task,
            session_id=session,
            snapshot_id=snapshot.snapshot_id,
            target_id=target.target_id,
            destination=destination or str(self.target),
        )

    def finished(self, session, started):
        transfer = self.service.backend._sessions[session].downloads[
            started.download_id
        ]
        self.wait_for(transfer.result.done, timeout=35)
        return transfer.result.result()
