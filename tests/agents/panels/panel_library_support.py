"""Panels over files in the task library, for tests of library panels."""

import json

from agents.panels.data_panel_support import DataPanelFixture


class LibraryPanelFixture:
    """DataPanelFixture with library files a panel may read."""

    setUpClass = classmethod(DataPanelFixture.setUpClass.__func__)
    tearDownClass = classmethod(DataPanelFixture.tearDownClass.__func__)
    setUp = DataPanelFixture.setUp
    tearDown = DataPanelFixture.tearDown
    command = DataPanelFixture.command
    wait_for = DataPanelFixture.wait_for
    request = DataPanelFixture.request
    task = DataPanelFixture.task
    window = DataPanelFixture.window
    artifact = DataPanelFixture.artifact

    def source(self, *, kind="text", extra=()):
        return json.dumps(
            {
                "version": 4,
                "name": "Linked daily notes",
                "widgets": [
                    {
                        "id": "notes",
                        "kind": kind,
                        "title": "Daily notes",
                        "library": {"folder_id": self.folder, "path": "notes.txt"},
                    },
                    *extra,
                ],
            }
        )

    def prepare(
        self, *, allow=True, content=b"SYNTHETIC_LINKED_NOTES", kind="text", extra=()
    ):
        self.folder = self.service.library.create_folder(
            f"Fixture folder {len(self.service.library.folders()) + 1}"
        )
        self.service.library.import_files(self.folder, [("notes.txt", content)])
        self.service.library.enable(self.folder, True)
        self.owner = self.task(grant=False)
        self.receipt = self.command(
            "panel.propose",
            task_id=self.owner.task_id,
            request_id="linked",
            source=self.source(kind=kind, extra=extra),
        )
        self.key = self.service.data_panels.profile_key("work", create=True)
        self.service.data_panels.resolve(
            self.owner.task_id,
            "linked",
            approve=True,
            profile="work",
            profile_key=self.key,
            library_access=allow,
        )

    def access(self, enabled, key=None):
        self.service.data_panels.set_source_access(
            self.owner.task_id, "linked", profile_key=key or self.key, enabled=enabled
        )
