"""Real HTML/bridge acceptance with synthetic conversations and local pages."""

import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtTest import QTest

from agents.chat import test_agent_sidebar as fixtures


class HtmlAgentTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.AgentSidebarTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.AgentSidebarTests.tearDownClass.__func__)
    setUp = fixtures.AgentSidebarTests.setUp
    tearDown = fixtures.AgentSidebarTests.tearDown
    wait_for = fixtures.AgentSidebarTests.wait_for
    command = fixtures.AgentSidebarTests.command
    sidebar = fixtures.AgentSidebarTests.sidebar
    connect_task = fixtures.AgentSidebarTests.connect_task

    def value(self, sidebar, script):
        results = []
        sidebar.surface.page.runJavaScript(script, results.append)
        self.wait_for(lambda: bool(results))
        return results[0]

    def loaded(self):
        window, sidebar = self.sidebar()
        self.wait_for(lambda: sidebar.surface.ready)
        self.wait_for(lambda: self.value(sidebar, "!!state"))
        return window, sidebar

    def input(self, sidebar, text):
        self.value(
            sidebar,
            f"composer.value = {json.dumps(text)}; composer.dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: sidebar.draft == text)

    def click(self, sidebar, identifier):
        self.value(
            sidebar, f"document.getElementById({json.dumps(identifier)}).click(); true"
        )

    def test_a_page_sent_with_a_message_is_a_chip_not_a_wall(self):
        _, sidebar = self.loaded()
        found = self.value(
            sidebar,
            """(() => {
              const box = document.createElement('div');
              userBody(box, 'What should I buy?\\n\\n[Attached tab: Kettles — https://shop.example/k]\\n'
                + 'Steel kettles last longest. '.repeat(50));
              const chip = box.querySelector('details.attachment');
              return [box.querySelector('.typed').textContent, chip.querySelector('summary').textContent,
                      chip.open, chip.querySelector('summary').title,
                      chip.querySelector('.attachment-text').textContent.startsWith('Steel kettles')];
            })()""",
        )
        self.assertEqual(
            found,
            [
                "What should I buy?",
                "Kettles (page attached)",
                False,
                "https://shop.example/k",
                True,
            ],
        )
        # A title with a dash of its own keeps it; the address is what follows
        # the last one.
        self.assertEqual(
            self.value(
                sidebar,
                """(() => { const box = document.createElement('div');
                  userBody(box, 'Sum up\\n\\n[Attached tab: Horse — Wikipedia — https://en.wikipedia.org/wiki/Horse]\\nHorses.');
                  const summary = box.querySelector('summary');
                  return [summary.textContent, summary.title]; })()""",
            ),
            [
                "Horse — Wikipedia (page attached)",
                "https://en.wikipedia.org/wiki/Horse",
            ],
        )
        # Only part of a long page fitted: the chip says how much went.
        from browser.reading.page_text import trimmed

        message = (
            "How fast?\n\n[Attached tab: Horse — https://en.example/Horse]\nHorses."
            + trimmed(7012, 214503)
        )
        self.assertEqual(
            self.value(
                sidebar,
                f"""(() => {{ const box = document.createElement('div');
                  userBody(box, {json.dumps(message)});
                  return box.querySelector('summary').textContent; }})()""",
            ),
            "Horse · read the first 3%",
        )
        # A page Steed couldn't read says so to you too, open, with why and
        # what to do: not only to the agent.
        from browser.reading.page_text import NO_TEXT

        message = "Sum up\n\n[Attached tab: Drawn — https://draw.example/]\n" + NO_TEXT
        self.assertEqual(
            self.value(
                sidebar,
                f"""(() => {{ const box = document.createElement('div');
                  userBody(box, {json.dumps(message)});
                  const chip = box.querySelector('details.attachment');
                  return [chip.querySelector('summary').textContent, chip.open,
                          chip.querySelector('.attachment-text').textContent]; }})()""",
            ),
            ["Drawn (couldn't be read)", True, NO_TEXT],
        )

    def test_a_margin_note_dropped_here_is_kept_in_the_chat(self):
        # Design reviews, 2026-12-02: drag the note beside the words into the
        # sidebar to keep it. Only its pass comes with the drag.
        _, sidebar = self.loaded()
        kept = []
        notes = SimpleNamespace(
            kept_by_pass=lambda value: kept.append(value) or True, close=lambda: None
        )
        sidebar.browser_window.__dict__["_margin_notes"] = notes
        script = """(type => { const data = new DataTransfer();
          data.setData(type, 'ab'.repeat(12));
          const over = new DragEvent('dragover', {dataTransfer: data, bubbles: true, cancelable: true});
          document.body.dispatchEvent(over);
          const lit = document.body.classList.contains('note-over');
          document.body.dispatchEvent(new DragEvent('drop', {dataTransfer: data, bubbles: true, cancelable: true}));
          return [over.defaultPrevented, lit, document.body.classList.contains('note-over')];
        })"""
        self.assertEqual(
            self.value(sidebar, script + "('application/x-steed-note')"),
            [True, True, False],
        )
        self.wait_for(lambda: kept == ["ab" * 12])
        # Anything else dragged here is not a note.
        self.assertEqual(
            self.value(sidebar, script + "('text/plain')"), [False, False, False]
        )
        self.assertEqual(kept, ["ab" * 12])

    def test_tokens_sit_in_the_message_box_and_quotes_read_as_quotes(self):
        # Round 14 (design): the quote and attached-page chips stacked above
        # the message box and took 70 px; a quote sent showed as "> evidence";
        # "Read by agent" was grey 10 px text over the bubble.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        quote = "From “Horse” (page attached):\n> some horses perform a pace."
        sidebar.attach_quote(task, quote, "some horses perform a pace.")
        self.wait_for(lambda: self.value(sidebar, "!$('attached').hidden"))
        self.assertEqual(
            self.value(
                sidebar,
                "(() => { const chip = $('attached').querySelector('.quote');"
                " return [!!chip.closest('.composer-box'), chip.getBoundingClientRect().height,"
                " !$('composer-chips').hidden, [...chip.querySelector('.chip-label').childNodes]"
                ".filter(n => !n.classList?.contains('sr-only')).map(n => n.textContent).join('')];"
                " })()",
            ),
            [True, 24, True, "“some horses perform a pace.”"],
        )
        sidebar.drop_quote()
        self.wait_for(lambda: self.value(sidebar, "$('composer-chips').hidden"))
        # Sent, a quote is a quote block with where it is from.
        self.service.messages.post_user(task, quote + "\n\nWhat's a pace?")
        self.service.messages.post_agent(
            task, "agent_1", "It's a gait:\n> two beats a stride\n\nLike a trot.", 0
        )
        sidebar.refresh()
        self.wait_for(
            lambda: self.value(sidebar, "!!document.querySelector('blockquote.quoted')")
        )
        self.assertEqual(
            self.value(
                sidebar,
                "(() => { const m = document.querySelector('.message.user');"
                " const q = m.querySelector('blockquote.quoted');"
                " return [q.firstChild.textContent, q.querySelector('cite').textContent,"
                " m.querySelector('.typed').textContent, m.textContent.includes('>')]; })()",
            ),
            ["some horses perform a pace.", "Horse", "What's a pace?", False],
        )
        self.assertEqual(
            self.value(
                sidebar,
                "document.querySelector('.message.agent .message-body blockquote')"
                ".textContent",
            ),
            "two beats a stride",
        )
        # Read by the agent: a tick on the bubble, its words on hover.
        self.service.messages.acknowledge(
            task, {"messages": self.service.messages.read(task)["messages"][:1]}
        )
        sidebar.refresh()
        self.wait_for(
            lambda: self.value(
                sidebar, "!!document.querySelector('.message.user.read .read-tick')"
            )
        )
        self.assertEqual(
            self.value(
                sidebar,
                "(() => { const m = document.querySelector('.message.user');"
                " return [m.querySelector('.read-tick').getAttribute('aria-label'),"
                " m.querySelector('.message-heading').hidden]; })()",
            ),
            ["Read by agent", True],
        )

    def test_a_reply_quoting_the_page_lights_it_up_there(self):
        # Round 14 (both design reviews, a magical idea): answers that quote
        # the page link back to the passage, which glows on the page. Steed
        # matches quotes word for word against the page text it has; pointed
        # at or clicked, the page scrolls there and the words glow.
        from PyQt6.QtCore import QUrl

        window, sidebar = self.loaded()
        tab = window.tabs[window.current_tab_index]
        page = (
            "<title>Horse</title><p>" + "Filler words for height. " * 200 + "</p>"
            "<p>Horses are able to sleep both standing up and lying down, with "
            "younger horses tending to sleep significantly more than adults.</p>"
        )
        tab.setHtml(page, QUrl("https://horses.example/horse"))
        self.wait_for(lambda: tab.title() == "Horse")
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.service.messages.post_user(
            task,
            "How do they sleep?\n\n[Attached tab: Horse — https://horses.example/horse]\n"
            "Horses are able to sleep both standing up and lying down, with younger "
            "horses tending to sleep significantly more than adults.",
        )
        self.service.messages.post_agent(
            task,
            "agent_1",
            "Both ways:\n> Horses are able to sleep both standing up and lying down\n\n"
            'And "a quote that is not on the page at all, made up" stays plain.',
            0,
        )
        sidebar.refresh()
        reply = sidebar.state["messages"][-1]
        self.assertEqual(
            reply["page_quotes"],
            [
                {
                    "text": "Horses are able to sleep both standing up and lying down",
                    "address": "https://horses.example/horse",
                    "title": "Horse",
                }
            ],
        )
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!!document.querySelector('.message.agent blockquote.on-page')"
                " && !document.querySelector('.message.agent .reply-show').hidden",
            )
        )
        self.assertEqual(
            self.value(sidebar, "document.querySelectorAll('.on-page').length"), 1
        )
        self.assertEqual(
            self.value(sidebar, "document.querySelector('.reply-show').textContent"),
            "Highlight on page",
        )
        found = []

        def glowing():
            found.clear()
            tab.page().runJavaScript(
                "[document.querySelectorAll('#steed-agent-highlight > div').length,"
                " scrollY]",
                found.append,
            )
            self.wait_for(lambda: found)
            return found[0]

        self.assertEqual(glowing()[0], 0)
        self.value(sidebar, "document.querySelector('.reply-show').click(); true")
        self.wait_for(lambda: glowing()[0] > 0)
        self.wait_for(lambda: glowing()[1] > 0)  # Scrolled to it.
        # Gone after a few seconds, nothing left in the page.
        self.wait_for(lambda: glowing()[0] == 0)
        # The page no longer has those words: Steed says so.
        tab.setHtml(
            "<title>Horse, changed</title><p>Changed.</p>",
            QUrl("https://horses.example/horse"),
        )
        self.wait_for(lambda: tab.title() == "Horse, changed")
        sidebar.highlight_on_page(
            "Horses are able to sleep both standing up and lying down",
            "https://horses.example/horse",
        )
        self.wait_for(lambda: "isn't on the page now" in sidebar.state.get("error", ""))

    def test_pointing_in_and_out_of_a_reply_throws_nothing(self):
        # Round 18 (ai): steed.log had "Uncaught TypeError: Cannot read
        # properties of null (reading 'contains')" eight times. The pointer
        # leaving anything in the chat, with no quote from the page pointed
        # at, read the quote it left (none).
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_agent(task, "agent_1", "A plain reply", 0)
        sidebar.refresh()
        self.wait_for(
            lambda: self.value(
                sidebar, "!!document.querySelector('.message.agent .message-body')"
            )
        )
        self.assertEqual(
            self.value(
                sidebar,
                """(() => {
                  const errors = [], seen = event => errors.push(event.message);
                  addEventListener('error', seen);
                  const reply = document.querySelector('.message.agent .message-body');
                  for (const kind of ['pointerover', 'pointerout'])
                    reply.dispatchEvent(new PointerEvent(kind,
                      {bubbles: true, relatedTarget: document.body}));
                  removeEventListener('error', seen);
                  return errors;
                })()""",
            ),
            [],
        )

    def test_a_reply_has_copy_retry_and_save_as_note(self):
        # Round 14 (design): "Copy" was the only action under a reply.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.service.messages.post_user(task, "Three facts about horses?")
        self.service.messages.post_agent(task, "agent_1", "They sleep standing.", 0)
        self.service.messages.post_user(task, "And ponies?")
        self.service.messages.post_agent(task, "agent_2", "**Ponies** are small.", 0)
        sidebar.refresh()
        tools = (
            "[...document.querySelectorAll('.message.agent')].map(m =>"
            " [...m.querySelectorAll('.message-tools button')]"
            ".filter(b => !b.hidden).map(b => b.textContent))"
        )
        self.wait_for(
            lambda: (
                self.value(sidebar, tools)
                == [["Copy", "Save as note"], ["Copy", "Retry", "Save as note"]]
            )
        )
        # Retry asks again, as a message of yours.
        self.value(
            sidebar,
            "document.querySelector('.reply-retry:not([hidden])').click(); true",
        )
        self.wait_for(lambda: len(self.service.messages.read(task)["messages"]) == 5)
        self.assertEqual(
            self.service.messages.read(task)["messages"][-1]["text"],
            "Try that again: answer my last message afresh.",
        )
        # Save as note: in the file library's Notes folder, as Markdown.
        self.value(
            sidebar,
            "[...document.querySelectorAll('.reply-note')][1].click(); true",
        )
        library = self.service.library
        self.wait_for(lambda: any(f["name"] == "Notes" for f in library.folders()))
        folder = next(f["id"] for f in library.folders() if f["name"] == "Notes")
        (row,) = library.list(folder)["entries"]
        self.assertTrue(row["path"].endswith(".md"), row)
        import base64

        saved = library.read(folder, row["path"], row["revision"])
        self.assertIn(
            "**Ponies** are small.", base64.b64decode(saved["data_base64"]).decode()
        )
        self.assertEqual(
            self.value(
                sidebar, "[...document.querySelectorAll('.reply-note')][1].textContent"
            ),
            "Saved to Notes",
        )

    def test_part_of_a_page_says_how_much_and_send_all_reads_the_rest(self):
        # Round 14 (design): "part sent: 7,692 of 99,873 characters" read as
        # plumbing. It says how much in words ("read the first 8%"), the
        # characters on hover, and Send all has the agent read the rest
        # (Steed's page reader, which reads on without asking for a page sent
        # in the chat) and answer again.
        from browser.reading.page_text import trimmed

        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.service.messages.post_user(
            task,
            "What evidence?\n\n[Attached tab: Horse - Wikipedia — "
            "https://en.wikipedia.org/wiki/Horse]\nHorses." + trimmed(7692, 99873),
        )
        sidebar.refresh()
        summary = "document.querySelector('.message.user details.attachment summary')"
        self.wait_for(
            lambda: (
                self.value(sidebar, f"{summary}?.textContent || ''")
                == "Horse - Wikipedia · read the first 8%"
            )
        )
        self.assertEqual(
            self.value(sidebar, f"{summary}.title"),
            "Its first 7,692 of 99,873 characters went with your message "
            "(https://en.wikipedia.org/wiki/Horse).",
        )
        self.input(sidebar, "My next question")
        self.value(sidebar, "document.querySelector('.send-all').click(); true")
        self.wait_for(lambda: len(self.service.messages.read(task)["messages"]) == 2)
        self.assertEqual(
            self.service.messages.read(task)["messages"][-1]["text"],
            "Read all of “Horse - Wikipedia” (https://en.wikipedia.org/wiki/Horse), "
            "not only the start I sent, and answer my question again with all of it.",
        )
        self.assertEqual(sidebar.draft, "My next question")  # Yours stays.
        # Only web addresses.
        self.assertFalse(sidebar.send_all("file:///etc/passwd", "x"))

    def test_a_page_the_agent_read_is_a_line_in_the_chat(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "How fast can a horse run?")
        self.service.store.record_event(
            task,
            "tab_read.answered",
            {"request_id": "r1", "offset": 0, "length": 20000, "total": 214503},
        )
        sidebar.refresh()
        self.wait_for(
            lambda: (
                self.value(
                    sidebar,
                    "document.querySelector('.message.note')?.textContent || ''",
                )
                == "The agent read the start of the page (a small part)."
            )
        )
        # Steed's note, not the agent's reply: nothing to copy, no name, and
        # a quiet line rather than a box like a message.
        self.assertEqual(
            self.value(
                sidebar,
                "[document.querySelectorAll('.message.note .copy-reply').length,"
                " document.querySelector('.message.note .message-heading').hidden,"
                " getComputedStyle(document.querySelector('.message.note"
                " .message-body')).borderTopStyle]",
            ),
            [0, True, "none"],
        )

    def test_the_hidden_sidebar_frees_its_page_and_comes_back_as_it_was(self):
        # Round 11 (power): memory held with no chat in view. Hidden a while,
        # the sidebar's page is freed, as the palette's is; shown again, the
        # chat and your draft are as they were.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Plan a trip")
        sidebar.refresh()
        self.input(sidebar, "And a hotel?")
        with patch("browser.agents.chat.agent_sidebar.PAGE_KEEP_MS", 50):
            sidebar.hide()
            self.wait_for(lambda: sidebar.surface.asleep)
        self.assertFalse(sidebar.surface.ready)
        self.assertIn(task, self.service.external_tasks)  # The chat runs on.
        sidebar.show()
        self.wait_for(lambda: sidebar.surface.ready)
        self.wait_for(lambda: self.value(sidebar, "composer.value") == "And a hotel?")
        self.assertIn(
            "Plan a trip",
            self.value(sidebar, "$('messages').textContent"),
        )
        # Shown again within the minute, nothing is freed; nor with memory
        # settings that keep the palette loaded (Preload and keep).
        with patch("browser.agents.chat.agent_sidebar.PAGE_KEEP_MS", 300):
            sidebar.hide()
            sidebar.show()
            for _ in range(5):
                time.sleep(0.1)
                self.app.processEvents()
        self.assertFalse(sidebar.surface.asleep)
        window = sidebar.browser_window
        with (
            patch("browser.agents.chat.agent_sidebar.PAGE_KEEP_MS", 50),
            patch.dict(window._memory, {"palette_keep_seconds": -1}),
        ):
            sidebar.hide()
            for _ in range(5):
                time.sleep(0.1)
                self.app.processEvents()
        self.assertFalse(sidebar.surface.asleep)
        sidebar.show()

    def test_a_reply_under_way_has_stop_beside_the_message_box(self):
        # Round 13 (ai): no obvious way to stop a running answer (Stop chat,
        # in the ⋯, ends the chat). While a reply is under way, Send is Stop:
        # it stops the reply and the chat stays; typing makes it Send again.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Plan a trip")
        with patch.object(sidebar, "_reply_under_way", return_value=True, create=True):
            sidebar.refresh()
            self.wait_for(
                lambda: self.value(sidebar, "$('send').classList.contains('stop')")
            )
            self.assertEqual(
                self.value(
                    sidebar,
                    "[$('send').getAttribute('aria-label'), $('send').disabled,"
                    " getComputedStyle(document.querySelector('.stop-square')).display,"
                    " getComputedStyle(document.querySelector('.send-arrow')).display]",
                ),
                ["Stop the reply", False, "block", "none"],
            )
            with patch.object(
                sidebar.providers, "stop_reply", return_value=True, create=True
            ) as stop:
                self.click(sidebar, "send")
                self.wait_for(lambda: stop.called)
            stop.assert_called_once_with(task)
            self.assertEqual(self.service.store.get(task).status, "created")
            self.input(sidebar, "And a hotel?")
            self.assertEqual(
                self.value(
                    sidebar,
                    "[$('send').classList.contains('stop'),"
                    " $('send').getAttribute('aria-label')]",
                ),
                [False, "Send"],
            )
        self.input(sidebar, "")
        sidebar.refresh()
        self.wait_for(
            lambda: not self.value(sidebar, "$('send').classList.contains('stop')")
        )

    def test_a_chat_whose_agent_stopped_unused_keeps_its_message_box(self):
        # Round 11 (power): idle agents held 526 MB. One left unused stops;
        # its chat keeps the message box, and a message starts it again.
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Plan a trip")
        self.service.interrupt_task(task, "rested")
        sidebar.refresh()
        self.wait_for(lambda: self.value(sidebar, "state.rested === true"))
        self.assertFalse(self.value(sidebar, "$('compose').hidden"))
        self.assertTrue(self.value(sidebar, "$('ended').hidden"))
        self.assertEqual(
            self.value(sidebar, "$('activity-title').textContent"),
            "The agent is paused",
        )
        # A new chat that paused another to start says so plainly (round 13,
        # ai: "'…' rests to make room (Steed runs two chats at once)").
        sidebar._state["set_aside"] = "Which of those tabs had a price"
        sidebar._publish()
        self.wait_for(
            lambda: self.value(sidebar, "$('others-note').textContent").startswith(
                "Paused “Which of those tabs had a price” to start this one; it "
                "picks up where it left off when you go back to it."
            )
        )
        sidebar._state["set_aside"] = ""
        # It couldn't start again (no room, say): your message comes back.
        with patch.object(sidebar, "_wake_and_send", return_value=False) as wake:
            self.input(sidebar, "Where were we?")
            self.click(sidebar, "send")
            self.wait_for(lambda: wake.called)
        self.wait_for(lambda: self.value(sidebar, "composer.value") == "Where were we?")
        self.assertTrue(self.value(sidebar, "!pendingSend"))
        with patch.object(sidebar, "_wake_and_send", return_value=True) as wake:
            self.click(sidebar, "send")
            self.wait_for(lambda: wake.called)
        # While it starts again, what you sent shows as sending.
        self.value(sidebar, "pendingSend = null; true")
        sidebar._held_sends[task] = ("Where were we?", 0)
        sidebar._publish()
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.querySelector('.message.user.sending')?.textContent || ''",
            ).startswith("YouSending…Where were we?")
        )
        sidebar._held_sends.clear()
        # Stop unused agents is chosen in Settings → Agents → New chats
        # (test_html_settings), not in the sidebar (round 14).

    def test_a_quiet_reply_says_so_with_retry_and_stop(self):
        # Round 11 (power): "Codex is thinking…" for 40+ seconds and nothing
        # else; a reply with no sign of life now says so, with what to do.
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertTrue(self.value(sidebar, "$('quiet').hidden"))
        with (
            patch.object(providers, "quiet", return_value=60, create=True),
            patch.object(providers, "retry", return_value=True, create=True) as retry,
            patch.object(
                providers, "stop_reply", return_value=True, create=True
            ) as stop,
        ):
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, "!$('quiet').hidden"))
            self.assertEqual(
                self.value(sidebar, "$('quiet-title').textContent"),
                "The agent isn't answering",
            )
            self.assertIn(
                "It may still be working, or its service may be stuck.",
                self.value(sidebar, "$('quiet-text').textContent"),
            )
            self.assertEqual(
                self.value(
                    sidebar,
                    "[...$('quiet').querySelectorAll('button')].map(b => b.textContent)",
                ),
                ["Retry", "Stop"],
            )
            self.value(sidebar, "$('quiet').querySelector('button').click(); true")
            self.wait_for(lambda: retry.called)
            self.value(
                sidebar, "$('quiet').querySelectorAll('button')[1].click(); true"
            )
            self.wait_for(lambda: stop.called)
        retry.assert_called_once_with(sidebar.state["task_id"])
        stop.assert_called_once_with(sidebar.state["task_id"])

    def test_pages_read_in_a_private_window_link_to_the_steps(self):
        # Round 11 (ai): "Claude Code read books.toscrape.com in a private
        # window" showed no way to see which pages.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Find the cheapest poetry book")
        record = self.service.store.record_event
        record(task, "session.open_requested", {"profile": "private"})
        record(task, "session.opened", {"session_id": "p", "url": ""})
        record(
            task,
            "session.navigation_requested",
            {"session_id": "p", "url": "https://books.example/poetry"},
        )
        record(task, "page.inspected", {"session_id": "p"})
        sidebar.refresh()
        self.wait_for(
            lambda: self.value(
                sidebar, "document.querySelector('.message.note .note-link') !== null"
            )
        )
        self.assertEqual(
            self.value(
                sidebar,
                "(() => { const note = document.querySelector('.message.note');"
                " const link = note.querySelector('.note-link');"
                " return [note.textContent, link.dataset.action]; })()",
            ),
            [
                "The agent read books.example in a private window. See which pages",
                "steps",
            ],
        )
        with patch.object(sidebar, "open_details") as opened:
            self.value(
                sidebar,
                "document.querySelector('.message.note .note-link').click(); true",
            )
            self.wait_for(lambda: opened.called)
        opened.assert_called_once_with("Steps")

    def test_numbered_lists_keep_counting_across_gaps_and_nested_content(self):
        _, sidebar = self.loaded()

        def lists(source):
            return self.value(
                sidebar,
                f"""(() => {{
                  const box = document.createElement('div');
                  markdown(box, {json.dumps(source)});
                  return [...box.querySelectorAll('ol, ul')].map(list => [
                    list.tagName, list.start || 0,
                    [...list.children].map(item => item.firstChild.textContent),
                    list.parentElement === box]);
                }})()""",
            )

        # Items set apart by blank lines are one list, 1, 2, 3.
        self.assertEqual(
            lists("1. **Horse:** fast\n\n2. Zebra\n\n3. Donkey"),
            [["OL", 1, ["Horse:", "Zebra", "Donkey"], True]],
        )
        # Indented text and a nested list stay inside their item.
        self.assertEqual(
            lists(
                "1. First\n   More about it.\n\n   A paragraph.\n   - a\n   - b\n"
                "2. Second\n```\ncode\n```\n3. Third"
            ),
            [
                ["OL", 1, ["First", "Second"], True],
                ["UL", 0, ["a", "b"], False],
                ["OL", 3, ["Third"], True],
            ],
        )
        # Split by a paragraph, the list carries on from its own number.
        self.assertEqual(
            lists("1. One\n2. Two\n\nA note.\n\n3. Three\n4. Four"),
            [["OL", 1, ["One", "Two"], True], ["OL", 3, ["Three", "Four"], True]],
        )
        self.assertEqual(
            self.value(
                sidebar,
                """(() => { const box = document.createElement('div');
                  markdown(box, '1. First\\n   More about it.\\n\\n   A paragraph.');
                  const item = box.querySelector('li');
                  return [item.childNodes.length, item.querySelector('p').textContent]; })()""",
            ),
            [4, "A paragraph."],
        )

    def test_a_table_in_a_narrow_sidebar_keeps_its_words_whole(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        details = "Collection of poetry and drawings, described as a special edition"
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="table",
            text="| Fact | Details |\n|---|---|\n"
            f"| Availability | {details} |\n| Reviews | 0 |\n"
            "| UPC | a897fe39b1053632 |",
        )
        self.wait_for(
            lambda: self.value(sidebar, "document.querySelectorAll('td').length === 6")
        )
        # The sidebar's width, as reviewers had it: narrower than the table.
        self.value(
            sidebar, "document.getElementById('messages').style.width = '300px'; true"
        )
        # Each word sits on one line: none is broken ("Availabilit / y").
        lines = self.value(
            sidebar,
            """[...document.querySelectorAll('.message.agent td, .message.agent th')]
              .filter(cell => !cell.textContent.includes(' '))
              .map(cell => {
                const range = document.createRange();
                range.selectNodeContents(cell);
                return [cell.textContent, new Set([...range.getClientRects()]
                  .map(rect => Math.round(rect.top))).size];
              })""",
        )
        self.assertEqual(
            lines,
            [
                ["Fact", 1],
                ["Details", 1],
                ["Availability", 1],
                ["Reviews", 1],
                ["0", 1],
                ["UPC", 1],
                ["a897fe39b1053632", 1],
            ],
        )
        # A table wider than the sidebar scrolls sideways in its own box.
        self.assertEqual(
            self.value(
                sidebar,
                "getComputedStyle(document.querySelector('.message-body .table')).overflowX",
            ),
            "auto",
        )

    def test_a_reply_copies_with_its_button_or_a_right_click(self):
        from PyQt6.QtWidgets import QApplication

        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        reply = (
            "**Kettles** compared:\n\n| Kettle | Price |\n|---|---|\n| Steel | £30 |"
        )
        self.command("conversation.reply", task_id=task, message_id="facts", text=reply)
        self.wait_for(
            lambda: self.value(sidebar, "document.querySelectorAll('td').length === 2")
        )
        clipboard = QApplication.clipboard()
        clipboard.clear()
        # Copy, under the reply: the words as written, and as shown, so the
        # table pastes as a table into a document or spreadsheet.
        self.assertEqual(
            self.value(
                sidebar, "$('messages').querySelector('.copy-reply').textContent"
            ),
            "Copy",
        )
        self.value(sidebar, "$('messages').querySelector('.copy-reply').click(); true")
        self.wait_for(lambda: clipboard.text() == reply)
        self.assertIn("<table>", clipboard.mimeData().html())
        self.assertIn("<strong>Kettles</strong>", clipboard.mimeData().html())
        self.assertEqual(
            self.value(
                sidebar, "$('messages').querySelector('.copy-reply').textContent"
            ),
            "Copied",
        )
        # Right-click on the reply: Copy reply, then Copy and Select all.
        clipboard.clear()
        view = sidebar.surface.view
        point = self.value(
            sidebar,
            """(() => { const r = document.querySelector('.message.agent p')
              .getBoundingClientRect(); return [r.left + 5, r.top + 5]; })()""",
        )
        from PyQt6.QtCore import QPoint

        QTest.mouseClick(
            view.focusProxy(),
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(int(point[0]), int(point[1])),
        )
        self.wait_for(lambda: sidebar.surface.context_menu is not None)
        menu = sidebar.surface.context_menu
        labels = [a.text().replace("&", "") for a in menu.actions() if a.text()]
        self.assertEqual(labels[0], "Copy reply")
        self.assertIn("Copy", labels)
        self.assertIn("Select all", [label.capitalize() for label in labels])
        menu.actions()[0].trigger()
        self.wait_for(lambda: clipboard.text() == reply)
        menu.close()
        # Only messages of the open chat are copied.
        self.assertFalse(sidebar.copy_message("not-a-message", ""))

    def test_a_note_that_a_chat_replied_goes_once_you_open_it(self):
        from browser.desktop.notifications import show_toast

        window, sidebar = self.loaded()
        self.connect_task(sidebar, "Codex: Plan a trip")
        other = self.command("task.create", objective="Codex: Find a kettle")
        self.service.external_connection(other.task_id, True)
        sidebar.refresh()
        replied = show_toast(window, "Codex replied", "A kettle.", about=other.task_id)
        needs = show_toast(
            window, "Codex needs your approval", "", stays=True, about=other.task_id
        )
        sidebar.select_task(other.task_id)
        self.assertEqual(sidebar.state["task_id"], other.task_id)
        self.assertNotIn(replied, window._toasts)
        # One that needs you stays until it is answered.
        self.assertIn(needs, window._toasts)
        needs.dismiss()

    def test_the_page_you_are_on_is_offered_to_the_chat(self):
        window, sidebar = self.loaded()
        tab = window.tabs[window.current_tab_index]
        tab.setHtml(
            "<title>Headphones</title><p>Our pick: the Sony WH-1000XM6.</p>",
            QUrl("https://reviews.example/best"),
        )
        self.wait_for(lambda: tab.title() == "Headphones")
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        offered = "!$('page-offer').hidden && $('offer-title').textContent"
        # Asked in the sidebar about "the site I have open": the message box
        # offers that page, one click from going with the message, and says
        # so: it is not attached until you click.
        self.wait_for(lambda: self.value(sidebar, offered) == "Headphones")
        self.assertEqual(
            self.value(sidebar, "$('offer-page').innerText.replace(/\\s+/g, ' ')"),
            "+ Attach this page: Headphones",
        )
        self.assertTrue(
            self.value(sidebar, "$('offer-page').title.startsWith('Not attached yet')")
        )
        self.click(sidebar, "offer-page")
        self.wait_for(lambda: self.value(sidebar, "$('page-offer').hidden"))
        # Once attached, it says so.
        self.assertIn(
            "Attached: Headphones", self.value(sidebar, "$('attached').textContent")
        )
        self.input(sidebar, "Which does this site rate best?")
        self.click(sidebar, "send")
        messages = lambda: self.service.messages.read(task)["messages"]  # noqa: E731
        self.wait_for(lambda: len(messages()) == 1)
        sent = messages()[0]["text"]
        self.assertTrue(sent.startswith("Which does this site rate best?"))
        self.assertIn("[Attached tab: Headphones — https://reviews.example/best]", sent)
        self.assertIn("Sony WH-1000XM6", sent)
        # This chat has it now: not offered again…
        sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, "state.current_page.sent"))
        self.assertTrue(self.value(sidebar, "$('page-offer').hidden"))
        # …until you are on another page; × leaves that one out.
        tab.setHtml(
            "<title>Earbuds</title><p>Small.</p>", QUrl("https://reviews.example/buds")
        )
        self.wait_for(lambda: tab.title() == "Earbuds")
        sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, offered) == "Earbuds")
        self.click(sidebar, "decline-page")
        self.wait_for(lambda: self.value(sidebar, "$('page-offer').hidden"))
        # Settings → Agents → New chats: add it for you (a chip you can
        # remove), or not.
        sidebar.set_page_offer("attach")
        tab.setHtml(
            "<title>Speakers</title><p>Loud.</p>", QUrl("https://reviews.example/loud")
        )
        self.wait_for(lambda: tab.title() == "Speakers")
        sidebar._publish()
        self.wait_for(
            lambda: (
                "Attached: Speakers" in self.value(sidebar, "$('attached').textContent")
            )
        )
        self.assertTrue(self.value(sidebar, "$('page-offer').hidden"))
        sidebar.set_page_offer("off")
        self.value(sidebar, "attached = []; renderAttached(); true")
        tab.setHtml(
            "<title>Radios</title><p>Old.</p>", QUrl("https://reviews.example/radio")
        )
        self.wait_for(lambda: tab.title() == "Radios")
        sidebar._publish()
        self.wait_for(
            lambda: self.value(sidebar, "state.current_page.title") == "Radios"
        )
        self.assertTrue(self.value(sidebar, "$('page-offer').hidden"))
        self.assertEqual(self.value(sidebar, "$('attached').textContent"), "")
        self.assertEqual(window.config.get("agent_page_offer"), "off")
        # A page of Steed's own is not offered.
        sidebar.set_page_offer("offer")
        tab.setHtml("<title>Notes</title>", QUrl("steed://newtab/"))
        self.wait_for(lambda: tab.url().scheme() == "steed")
        sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, "state.current_page === null"))

    def test_a_question_about_this_page_takes_the_offered_page_along(self):
        # Round 11 (power): "Summarise this page in two sentences" with
        # "+ Attach this page" showing went without it, and Steed then asked
        # "Let Claude Code read this page?". Your words say which page.
        window, sidebar = self.loaded()
        tab = window.tabs[window.current_tab_index]
        tab.setHtml(
            "<title>uBlock</title><p>A content blocker for Chrome.</p>",
            QUrl("https://store.example/ublock"),
        )
        self.wait_for(lambda: tab.title() == "uBlock")
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        offered = "!$('page-offer').hidden && $('offer-title').textContent"
        self.wait_for(lambda: self.value(sidebar, offered) == "uBlock")
        messages = lambda: self.service.messages.read(task)["messages"]  # noqa: E731
        # A question about something else leaves it out.
        self.input(sidebar, "What is a content blocker?")
        self.click(sidebar, "send")
        self.wait_for(lambda: len(messages()) == 1)
        self.assertNotIn("[Attached tab:", messages()[0]["text"])
        self.wait_for(lambda: self.value(sidebar, offered) == "uBlock")
        # One about this page takes it, as a click on the offer would.
        self.input(sidebar, "Summarise this page in two sentences.")
        self.click(sidebar, "send")
        self.wait_for(lambda: len(messages()) == 2)
        sent = messages()[1]["text"]
        self.assertTrue(sent.startswith("Summarise this page in two sentences."))
        self.assertIn("[Attached tab: uBlock — https://store.example/ublock]", sent)
        self.assertIn("A content blocker for Chrome.", sent)
        # Left out with ×, it stays out.
        tab.setHtml("<title>Radios</title><p>Old.</p>", QUrl("https://store.example/r"))
        self.wait_for(lambda: tab.title() == "Radios")
        sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, offered) == "Radios")
        self.click(sidebar, "decline-page")
        self.wait_for(lambda: self.value(sidebar, "$('page-offer').hidden"))
        self.input(sidebar, "Is this page any good?")
        self.click(sidebar, "send")
        self.wait_for(lambda: len(messages()) == 3)
        self.assertNotIn("[Attached tab:", messages()[2]["text"])

    def test_a_page_steed_attached_is_a_chip_you_can_take_off(self):
        window, sidebar = self.loaded()
        tab = window.tabs[window.current_tab_index]
        tab.setHtml(
            "<title>Duterte trial</title><p>The Hague.</p>",
            QUrl("https://news.example/icc"),
        )
        self.wait_for(lambda: tab.title() == "Duterte trial")
        task = self.connect_task(sidebar)
        # Ask Agent About Selection (or This Page) attaches the page: the
        # message box says so, before you send.
        sidebar.attach_tab(task, tab)
        sidebar._publish()
        self.wait_for(
            lambda: self.value(sidebar, "$('attached').textContent").startswith(
                "Attached: Duterte trial"
            )
        )
        self.assertTrue(self.value(sidebar, "$('page-offer').hidden"))
        self.value(sidebar, "$('attached').querySelector('button').click(); true")
        self.wait_for(lambda: self.value(sidebar, "$('attached').hidden"))
        self.assertNotIn(task, sidebar._attached)

    def test_words_you_selected_are_a_chip_and_go_before_your_question(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        quote = (
            "From “Horse” (page attached):\n> some horses perform a two-beat pace,"
            " instead of the trot."
        )
        sidebar.attach_quote(
            task, quote, "some horses perform a two-beat pace, instead of the trot."
        )
        # A chip above an empty message box (not the words in it), and the
        # box asks for your question.
        self.wait_for(
            lambda: self.value(sidebar, "$('attached').textContent").startswith(
                "Quote: “some horses perform a two-beat pace, instead of the trot.”"
            )
        )
        self.assertEqual(self.value(sidebar, "composer.value"), "")
        self.assertEqual(
            self.value(sidebar, "composer.placeholder"),
            "Ask about the words you selected…",
        )
        self.assertEqual(
            self.value(sidebar, "$('attached').querySelector('.quote').title"), quote
        )
        # Sent: the words go first, then what you typed; the chip goes.
        self.input(sidebar, "What's a pace?")
        self.value(sidebar, "send(); true")
        self.wait_for(lambda: self.service.messages.read(task)["messages"])
        (sent,) = self.service.messages.read(task)["messages"]
        self.assertEqual(sent["text"], quote + "\n\nWhat's a pace?")
        self.wait_for(lambda: self.value(sidebar, "$('attached').hidden"))
        self.assertIsNone(sidebar.state["quote"])
        # A long quote is cut with "…" and its × stays in view.
        sidebar.attach_quote(task, quote, "Besides these basic gaits, " * 6)
        self.wait_for(lambda: self.value(sidebar, "!$('attached').hidden"))
        self.assertTrue(
            self.value(
                sidebar,
                """(() => { const chip = $('attached').querySelector('.quote');
                  const box = $('composer-chips').getBoundingClientRect();
                  const x = chip.querySelector('button').getBoundingClientRect();
                  return x.width > 0 && x.right <= box.right + 1; })()""",
            )
        )
        # × leaves the words out.
        sidebar.attach_quote(task, quote, "two-beat pace")
        self.wait_for(
            lambda: "two-beat pace" in self.value(sidebar, "$('attached').textContent")
        )
        self.value(
            sidebar, "$('attached').querySelector('.quote button').click(); true"
        )
        self.wait_for(lambda: self.value(sidebar, "$('attached').hidden"))
        self.assertIsNone(sidebar.state["quote"])

    def test_the_chat_follows_new_replies_unless_you_scrolled_up(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        replies = [0]

        def reply():
            replies[0] += 1
            self.command(
                "conversation.reply",
                task_id=task,
                message_id=f"reply-{replies[0]}",
                text=f"Reply {replies[0]}\n\n" + "A long line of text. " * 40,
            )
            count = replies[0]
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    f"document.querySelectorAll('.message.agent').length === {count}",
                )
            )

        at_end = "nearEnd(document.getElementById('messages'))"
        pill = "!document.getElementById('new-reply').hidden"
        for _ in range(6):
            reply()
        self.wait_for(lambda: self.value(sidebar, at_end))
        self.assertFalse(self.value(sidebar, pill))
        # A notice that takes room above in the same update as a reply does
        # not leave the reply out of sight.
        sidebar._error = "A notice that takes a few lines of room. " * 8
        reply()
        self.wait_for(
            lambda: self.value(sidebar, "!document.getElementById('error').hidden")
        )
        self.wait_for(lambda: self.value(sidebar, at_end))
        sidebar._error = ""
        # Scrolled up to read: it stays put and says a reply came.
        self.value(
            sidebar,
            "$('messages').dispatchEvent(new WheelEvent('wheel',"
            " {deltaY: -400, bubbles: true})); $('messages').scrollTop = 0; true",
        )
        self.wait_for(lambda: self.value(sidebar, "followEnd === false"))
        reply()
        self.wait_for(lambda: self.value(sidebar, pill))
        self.assertEqual(
            self.value(sidebar, "document.getElementById('messages').scrollTop"), 0
        )
        self.click(sidebar, "new-reply")
        self.wait_for(lambda: self.value(sidebar, at_end))
        self.assertFalse(self.value(sidebar, pill))
        # Back at the end, the next reply is followed again.
        reply()
        self.wait_for(lambda: self.value(sidebar, at_end))
        self.assertFalse(self.value(sidebar, pill))

    def test_another_agents_chat_carries_this_conversation_as_a_chip(self):
        _, sidebar = self.loaded()
        agents = [("codex", "Codex"), ("claude", "Claude Code")]
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        with (
            patch.object(sidebar, "_agent_choices", return_value=agents),
            patch.object(sidebar, "chat_agent", return_value="codex"),
            patch.object(sidebar, "_ask_switch", return_value=None) as asked,
        ):
            sidebar.refresh()
            pick = "document.getElementById('chat-agent')"
            self.wait_for(lambda: self.value(sidebar, f"{pick}.value === 'codex'"))
            # Cancelled: the list shows this chat's agent again.
            self.value(
                sidebar,
                f"{pick}.value = 'claude'; {pick}.dispatchEvent(new Event('change'));"
                " true",
            )
            self.wait_for(lambda: asked.called)
            self.wait_for(
                lambda: self.value(
                    sidebar, f"{pick}.value === 'codex' && carryTo === null"
                )
            )
        # A chat carrying on another agent's conversation says so by the
        # message box, and × leaves it out.
        sidebar._carried[task] = ("Codex", "You: Plan a trip\n\nCodex: Oslo.")
        sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, "!$('carried').hidden"))
        self.assertEqual(
            self.value(sidebar, "$('carried-text').textContent"),
            "Earlier conversation with Codex",
        )
        self.click(sidebar, "drop-carried")
        self.wait_for(lambda: self.value(sidebar, "$('carried').hidden"))
        self.assertNotIn(task, sidebar._carried)
        # Sent, it is a chip in your message, not a wall of text.
        self.assertEqual(
            self.value(
                sidebar,
                """(() => { const box = document.createElement('div');
                  userBody(box, 'And a hotel?\\n\\n[Earlier conversation: with Codex]\\n'
                    + 'You: Plan a trip');
                  return [box.querySelector('.typed').textContent,
                          box.querySelector('summary').textContent]; })()""",
            ),
            ["And a hotel?", "Earlier conversation with Codex"],
        )

    def test_the_model_chip_follows_the_agent_you_switch_to_at_once(self):
        # Round 9 (ai): right after choosing Codex, while Steed asked whether
        # to carry the conversation over, the chip beside it still said
        # "Sonnet", Claude Code's model.
        from browser.agents.providers import agent_models

        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        agents = [("codex", "Codex"), ("claude", "Claude Code")]
        agent_models.remember_list(
            window.config,
            "codex",
            [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.2-astra", "GPT-6.2-Astra")],
            "gpt-6.2-sol",
        )
        agent_models.choose(window.config, "codex", "gpt-6.2-astra")
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        chip = "[$('chat-agent').value, $('chat-model').selectedOptions[0]?.text, $('chat-model').disabled]"
        seen = []

        def asked(previous, agent):
            # While the question is open: the agent you picked, and the model
            # its new chat starts with (yours for Codex), not yet to change.
            self.wait_for(lambda: self.value(sidebar, chip)[0] == "codex")
            self.wait_for(lambda: self.value(sidebar, chip)[1] == "GPT-6.2 Astra")
            seen.append(self.value(sidebar, chip))
            return None  # Cancel.

        with (
            patch.object(sidebar, "_agent_choices", return_value=agents),
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="sonnet", create=True),
            patch.object(sidebar, "_ask_switch", side_effect=asked),
        ):
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, chip)[:2] == ["claude", "Sonnet"])
            self.value(
                sidebar,
                "$('chat-agent').value = 'codex';"
                " $('chat-agent').dispatchEvent(new Event('change')); true",
            )
            self.wait_for(lambda: bool(seen))
            self.assertEqual(seen, [["codex", "GPT-6.2 Astra", True]])
            # Cancelled: this chat's agent and model again.
            self.wait_for(
                lambda: self.value(sidebar, chip) == ["claude", "Sonnet", False]
            )

    def test_new_chat_is_labelled_and_the_chats_agent_is_by_the_message_box(self):
        _, sidebar = self.loaded()
        agents = [("codex", "Codex"), ("claude", "Claude Code")]
        with patch.object(sidebar, "_agent_choices", return_value=agents):
            sidebar.set_agent("claude")
            self.wait_for(lambda: self.value(sidebar, "state.new_agent === 'claude'"))
            self.assertEqual(
                self.value(
                    sidebar,
                    "[document.getElementById('new-chat').textContent,"
                    " document.getElementById('new-chat').title]",
                ),
                [
                    "New chat",
                    "Start a new chat with Claude Code. Your other chats keep going.",
                ],
            )
            task = self.connect_task(sidebar)
            # A chat Steed does not run has no agent to switch.
            self.wait_for(lambda: self.value(sidebar, "state.active"))
            self.assertTrue(
                self.value(sidebar, "document.getElementById('chat-agent').hidden")
            )
            with (
                patch.object(sidebar, "chat_agent", return_value="codex"),
                patch.object(sidebar, "switch_agent") as switch,
            ):
                sidebar.refresh()
                self.wait_for(
                    lambda: self.value(sidebar, "state.chat_agent === 'codex'")
                )
                pick = "document.getElementById('chat-agent')"
                self.assertEqual(
                    self.value(sidebar, f"[{pick}.hidden, {pick}.value]"),
                    [False, "codex"],
                )
                self.assertIn("Codex", self.value(sidebar, f"{pick}.title"))
                self.value(
                    sidebar,
                    f"{pick}.value = 'claude';"
                    f" {pick}.dispatchEvent(new Event('change')); true",
                )
                self.wait_for(lambda: switch.called)
                switch.assert_called_once_with("claude")
        self.assertEqual(sidebar.state["task_id"], task)

    def test_the_chat_list_closes_when_steed_opens_a_chat_for_you(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar, "Codex: Plan a trip")
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        other = self.command("task.create", objective="Codex: Find a kettle")
        self.service.external_connection(other.task_id, True)
        opened = "document.getElementById('workspace').classList.contains('chats-open')"
        # You looked at Chats and left the list open (the sidebar may even
        # have been closed meanwhile)...
        self.click(sidebar, "chats-toggle")
        self.wait_for(lambda: self.value(sidebar, opened))
        # ...then Extract This (or a notification) opens another chat: the
        # list folds away, so it does not sit over the answer.
        sidebar.select_task(other.task_id)
        self.wait_for(
            lambda: self.value(sidebar, f"state.task_id === '{other.task_id}'")
        )
        self.assertFalse(self.value(sidebar, opened))
        self.assertEqual(
            self.value(sidebar, "$('chats-toggle').getAttribute('aria-expanded')"),
            "false",
        )
        # A draft put in the open chat for you (Ask Agent About This Page on
        # the page it is about) closes it too: the message box takes the keys.
        self.click(sidebar, "chats-toggle")
        self.wait_for(lambda: self.value(sidebar, opened))
        sidebar.set_draft("About this page\n\n", prepared=True)
        sidebar.focus_composer()
        self.wait_for(lambda: not self.value(sidebar, opened))
        self.wait_for(
            lambda: self.value(sidebar, "document.activeElement === composer")
        )

    def test_a_draft_put_in_for_you_takes_the_keyboard_at_its_end(self):
        window, sidebar = self.loaded()
        self.connect_task(sidebar)
        tab = window.tabs[window.current_tab_index]
        tab.setFocus()
        sidebar.set_draft("On the page “Horse”:\n> They were domesticated.\n\n")
        sidebar.focus_composer()
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.activeElement === composer"
                " && composer.selectionStart === composer.value.length"
                " && composer.value.endsWith('domesticated.\\n\\n')",
            )
        )
        self.assertTrue(sidebar.surface.view.hasFocus())

    def test_a_draft_put_in_for_you_sends_with_enter_like_one_you_typed(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        tab = window.tabs[window.current_tab_index]
        tab.setHtml(
            "<title>Pizza</title><form><input name=n></form>",
            QUrl("https://pizza.example/order"),
        )
        self.wait_for(lambda: tab.title() == "Pizza")
        # Ask Agent To → Extract This: a request ready to go, the page with it.
        draft = "Pull the main facts.\n\nAbout “Pizza” (page attached)\n\n"
        sidebar.set_draft(draft, prepared=True)
        sidebar.attach_tab(task, tab)
        self.wait_for(lambda: self.value(sidebar, "state.draft_prepared"))
        sidebar.focus_composer()
        self.wait_for(
            lambda: self.value(sidebar, "document.activeElement === composer")
        )
        messages = lambda: self.service.messages.read(task)["messages"]  # noqa: E731
        # Enter sends it, as it sends what you type (Shift+Enter adds a
        # line). Reading the page takes a moment: what you sent leaves the
        # box at once, and what you type meanwhile is your next message.
        reads = []
        with patch(
            "browser.reading.page_text.read_tab_text",
            side_effect=lambda tab, config, callback, wait_ms=None: reads.append(
                callback
            ),
        ):
            QTest.keyClick(sidebar.surface.view.focusProxy(), Qt.Key.Key_Return)
            self.wait_for(lambda: reads)
        self.wait_for(lambda: self.value(sidebar, "composer.value === ''"))
        self.input(sidebar, "And large, please.")
        reads[0]("Customer name")
        self.wait_for(lambda: len(messages()) == 1)
        self.assertTrue(messages()[0]["text"].startswith(draft.strip()))
        self.assertIn("Customer name", messages()[0]["text"])
        self.wait_for(lambda: self.value(sidebar, "!pendingSend"))
        self.assertEqual(self.value(sidebar, "composer.value"), "And large, please.")
        self.assertEqual(sidebar.draft, "And large, please.")
        # Not sent (too long for one message): it comes back in the box,
        # before what you typed since.
        self.input(sidebar, "é" * 4097)
        self.click(sidebar, "send")
        self.wait_for(lambda: self.value(sidebar, "!pendingSend"))
        self.wait_for(lambda: sidebar.draft == "é" * 4097)
        self.assertEqual(self.value(sidebar, "composer.value"), "é" * 4097)
        self.assertEqual(len(messages()), 1)
        # The chat goes away as you send (before Steed has it): nothing is
        # lost, it comes back.
        self.input(sidebar, "")
        self.value(
            sidebar,
            "pendingSend = {context, version: draftVersion + 1, text: 'Hold this'};"
            " const gone = structuredClone(state); gone.active = false;"
            " window.steedUI.render(gone); true",
        )
        self.assertEqual(
            self.value(sidebar, "[composer.value, !pendingSend]"), ["Hold this", True]
        )
        self.wait_for(lambda: sidebar.draft == "Hold this")
        self.assertEqual(len(messages()), 1)

    def test_the_chat_shows_what_its_agent_reported_using(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertTrue(
            self.value(sidebar, "document.getElementById('usage-wrap').hidden")
        )
        for tokens, cost in ((50000, 0.12), (8000, 0.04)):
            self.service.store.record_event(
                task,
                "agent.usage",
                {"input_tokens": tokens, "cost_usd": cost, "agent": "Claude Code"},
            )
        self.service.changed.emit()
        # One short line; whose account it is and the rest are a click away.
        self.wait_for(
            lambda: (
                self.value(
                    sidebar,
                    "!document.getElementById('usage-wrap').hidden &&"
                    " document.getElementById('usage-text').textContent",
                )
                == "This chat: about $0.16 · 58k tokens (plan not reported)"
            )
        )
        # Round 11: in plain words beside the tokens, what makes them grow.
        self.assertEqual(
            self.value(sidebar, "$('usage-plain').textContent"),
            "Long pages and long chats use more. At 250k tokens Steed suggests a "
            "new chat, which starts small.",
        )
        # Round 14 (design): not a line over the chat but a small ring on the
        # message box's row, filling toward the size where Steed suggests a
        # new chat; the words are in what it opens. The chat's card is the
        # connection's dot and state.
        self.assertEqual(
            self.value(
                sidebar,
                "[!!$('usage').closest('.composer-tools'), !!$('usage').closest('#activity'),"
                " $('usage-arc').style.strokeDasharray, $('usage-fill').style.width]",
            ),
            [True, False, "23.2, 100", "23.2%"],
        )
        self.assertTrue(self.value(sidebar, "$('activity').classList.contains('calm')"))
        self.assertTrue(self.value(sidebar, "$('usage-more').hidden"))
        self.click(sidebar, "usage")
        self.wait_for(lambda: self.value(sidebar, "!$('usage-more').hidden"))
        self.assertTrue(
            self.value(sidebar, "$('usage-what').textContent").startswith(
                "Tokens measure the text"
            )
        )
        # Round 13: an agent that doesn't say what its use comes out of is
        # not guessed at.
        detail = self.value(sidebar, "$('usage-detail').textContent")
        self.assertTrue(
            detail.startswith("About $0.16 at API prices. Plan not reported: "), detail
        )
        self.assertTrue(
            detail.endswith(
                "didn't say which plan or account it uses (a plan's limits, or your "
                "bill if you pay as you go). Steed charges nothing."
            ),
            detail,
        )
        # A reply under way: its tokens count in as they come, and the cost
        # says more is coming (round 9: "$0.08" stood still from 17k to 219k
        # tokens, then jumped to $0.39).
        under_way = {"input_tokens": 200000, "output_tokens": 1000, "cached_tokens": 0}
        with patch.object(
            sidebar.providers, "so_far", lambda _task: under_way, create=True
        ):
            sidebar.refresh()
            self.wait_for(
                lambda: (
                    self.value(sidebar, "$('usage-text').textContent")
                    == "This chat: about $0.16 + … · 259k tokens (plan not reported)"
                )
            )
            self.assertIn(
                "before the reply under way (its cost comes when it ends)",
                self.value(sidebar, "$('usage-detail').textContent"),
            )
        sidebar.refresh()
        self.wait_for(
            lambda: (
                self.value(sidebar, "$('usage-text').textContent")
                == "This chat: about $0.16 · 58k tokens (plan not reported)"
            )
        )
        # Mostly read again from the agent's cache: many tokens, little cost,
        # and the line says why.
        self.service.store.record_event(
            task,
            "agent.usage",
            {"input_tokens": 200000, "cached_tokens": 190000, "agent": "Claude Code"},
        )
        self.service.changed.emit()
        self.wait_for(
            lambda: (
                self.value(sidebar, "$('usage-text').textContent")
                == "This chat: about $0.16 (where reported) · 258k tokens (plan not "
                "reported)"
            )
        )
        self.assertTrue(
            self.value(sidebar, "$('usage-detail').textContent").startswith(
                "258k tokens (190k of them read again from its cache, which "
                "costs less). About $0.16"
            )
        )
        self.assertIn("not from Steed", self.value(sidebar, "$('usage').title"))
        self.assertIn(
            "a plan or account it didn't report",
            self.value(sidebar, "$('usage').title"),
        )
        # Ask me before a chat passes $N: off until you choose an amount, and
        # offered where the use is (round 11: a link tucked inside the
        # details), as well as in Settings → Agents → Spending.
        self.assertIn("$1", self.value(sidebar, "$('usage-cost-ask').textContent"))
        self.assertFalse(self.value(sidebar, "$('usage-ask').hidden"))
        self.assertEqual(self.value(sidebar, "$('usage-cost-ask').value"), "0")
        self.assertEqual(
            self.value(sidebar, "$('usage-cost-ask').selectedOptions[0].textContent"),
            "Don't ask",
        )
        self.assertFalse(self.value(sidebar, "$('ask-cost').hidden"))
        # Chosen in the menu, it is the amount.
        self.value(
            sidebar,
            "$('usage-cost-ask').value = '2';"
            " $('usage-cost-ask').dispatchEvent(new Event('change')); true",
        )
        self.wait_for(lambda: window.config.get("agent_chat_cost_ask") == 2.0)
        self.wait_for(lambda: self.value(sidebar, "$('usage-cost-ask').value") == "2")
        sidebar.set_cost_ask("0")
        # The link opens the one place for both amounts: Settings → Agents
        # → Spending.
        with patch.object(window, "_open_settings") as opened:
            self.click(sidebar, "ask-cost")
            self.wait_for(lambda: opened.called)
        self.assertEqual(opened.call_args.args, ("agents",))
        self.assertEqual(opened.call_args.kwargs, {"intent": "spending"})
        # An amount of your own, too.
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("$3.50", True)
        ) as asked:
            self.value(
                sidebar,
                "$('usage-cost-ask').value = '__other';"
                " $('usage-cost-ask').dispatchEvent(new Event('change')); true",
            )
            self.wait_for(lambda: window.config.get("agent_chat_cost_ask") == 3.5)
        asked.assert_called_once()
        self.wait_for(lambda: self.value(sidebar, "$('usage-cost-ask').value") == "3.5")
        self.assertIn("$3.50", self.value(sidebar, "$('usage-cost-ask').textContent"))
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("lots", True)
        ):
            sidebar.set_cost_ask("__other")
        self.assertEqual(window.config.get("agent_chat_cost_ask"), 3.5)
        self.assertIn("above $0", sidebar.state["error"])
        self.value(
            sidebar,
            "$('usage-cost-ask').value = '1';"
            " $('usage-cost-ask').dispatchEvent(new Event('change')); true",
        )
        self.wait_for(lambda: window.config.get("agent_chat_cost_ask") == 1.0)
        # Past it, the chat says so, with a way on.
        with patch.object(
            window.profile_manager.registry.agent_providers,
            "cost_hold",
            return_value=(1.12, 1.0),
            create=True,
        ):
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, "!$('cost-held').hidden"))
        self.assertEqual(
            self.value(sidebar, "$('cost-held-title').textContent"),
            "This chat has used $1.12",
        )
        self.assertEqual(
            self.value(
                sidebar,
                "[...$('cost-held').querySelectorAll('button')].map(b => b.textContent)",
            ),
            ["Keep going", "Stop chat"],
        )

    def test_token_details_fold_away_again(self):
        # Round 10 (ai): opened once, the token details stayed open, and with
        # a notice took about half the chat until collapsed by hand.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.service.store.record_event(
            task,
            "agent.usage",
            {"input_tokens": 50000, "cost_usd": 0.12, "agent": "Claude Code"},
        )
        self.service.changed.emit()
        self.wait_for(lambda: self.value(sidebar, "!$('usage').hidden"))
        shown = "!$('usage-more').hidden"
        self.assertFalse(self.value(sidebar, shown))  # Folded to begin with.
        # A click anywhere else folds them, as the chat list closes.
        self.click(sidebar, "usage")
        self.wait_for(lambda: self.value(sidebar, shown))
        self.value(
            sidebar,
            "$('usage-more').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));"
            " true",
        )
        self.assertTrue(self.value(sidebar, shown))  # Inside them: they stay.
        self.value(
            sidebar,
            "composer.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));"
            " true",
        )
        self.assertFalse(self.value(sidebar, shown))
        self.assertEqual(
            self.value(sidebar, "$('usage').getAttribute('aria-expanded')"), "false"
        )
        # So does Escape, and sending a message.
        self.click(sidebar, "usage")
        self.wait_for(lambda: self.value(sidebar, shown))
        self.value(
            sidebar,
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); true",
        )
        self.assertFalse(self.value(sidebar, shown))
        self.click(sidebar, "usage")
        self.wait_for(lambda: self.value(sidebar, shown))
        self.input(sidebar, "And the cheaper one?")
        self.click(sidebar, "send")
        self.wait_for(lambda: not self.value(sidebar, shown))

    def test_a_long_chat_says_so_once_with_new_chat_beside_it(self):
        # Round 13 (the user's call): past about 250k tokens, one quiet line
        # where the chat passed it, never a limit or a question; a new chat
        # is a click away.
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        notes = (
            "[...document.querySelectorAll('.message.note')].map(n => n.textContent)"
        )

        def report(tokens):
            self.service.store.record_event(
                task, "agent.usage", {"input_tokens": tokens, "agent": "Codex"}
            )
            self.service.changed.emit()

        report(200000)
        self.wait_for(lambda: self.value(sidebar, "state.usage") == "200k tokens")
        self.assertEqual(self.value(sidebar, notes), [])
        report(60000)
        said = (
            "This chat has used 250k tokens. Long tasks re-read the whole chat "
            "each step; a new chat starts small. New chat"
        )
        self.wait_for(lambda: self.value(sidebar, notes) == [said])
        # Once: more of it says nothing more.
        report(400000)
        self.wait_for(lambda: self.value(sidebar, "state.usage") == "660k tokens")
        self.assertEqual(self.value(sidebar, notes), [said])
        # Its New chat starts one.
        with patch.object(sidebar, "start_chat") as started:
            self.value(
                sidebar,
                "document.querySelector('.message.note [data-action=new_chat]')"
                ".click(); true",
            )
            self.wait_for(lambda: started.called)
        # Your size, or never.
        window.config.set("agent_long_chat_note", 0)
        sidebar.refresh()
        self.wait_for(lambda: self.value(sidebar, notes) == [])
        window.config.set("agent_long_chat_note", 100000)
        sidebar.refresh()
        self.wait_for(
            lambda: self.value(sidebar, notes) == [said.replace("250k", "100k")]
        )
        window.config.set("agent_long_chat_note", 250000)

    def test_the_cost_line_says_who_pays(self):
        # Round 10 (everyday): "This chat: about $0.35 · 77k tokens" made
        # every question feel like it cost money, and nothing said who pays.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))

        def used(billing, cost, plan=None):
            for tokens in (50000, 8000):
                self.service.store.record_event(
                    task,
                    "agent.usage",
                    {
                        "input_tokens": tokens,
                        "agent": "Claude Code",
                        **({"cost_usd": cost / 2} if cost else {}),
                        **({"billing": billing} if billing else {}),
                        **({"plan": plan} if plan else {}),
                    },
                )
            self.service.changed.emit()

        def line():
            return self.value(sidebar, "$('usage-text').textContent")

        def detail():
            return self.value(sidebar, "$('usage-detail').textContent")

        # On a Claude plan a question has no price of its own: the tokens
        # count toward the plan, as Codex's line says it; what they would
        # cost at API prices is in the details.
        used("claude_plan", 0.16)
        self.wait_for(lambda: line() == "This chat: 58k tokens on your Claude plan")
        self.assertEqual(
            detail(),
            "About $0.16 at API prices, on your Claude plan: it counts toward its "
            "usage limits, with no price per question. Steed charges nothing.",
        )
        self.assertIn("its usage limits", self.value(sidebar, "$('usage').title"))
        # Round 13: the plan's name, where the agent said it.
        used("claude_plan", 0.16, plan="Max")
        self.wait_for(
            lambda: line() == "This chat: 116k tokens on your Claude Max plan"
        )
        self.assertTrue(
            detail().startswith("About $0.32 at API prices, on your Claude Max plan:")
        )
        self.assertIn(
            "It comes out of your Claude Max plan",
            self.value(sidebar, "$('usage').title"),
        )
        # With an API key: the price, and whose key it is billed to.
        used("anthropic_api", 0.16)
        self.wait_for(
            lambda: (
                line()
                == "This chat: about $0.48 · 174k tokens on your Anthropic API key"
            )
        )
        self.assertEqual(
            detail(),
            "About $0.48 at API prices, on your Anthropic API key: billed to it as "
            "you go. Steed charges nothing.",
        )
        # Codex with an API key reports tokens only: whose account, still.
        used("openai_api", 0)
        self.wait_for(
            lambda: (
                line()
                == "This chat: about $0.48 (where reported) · 232k tokens on your "
                "OpenAI API account"
            )
        )

    def test_codex_on_a_chatgpt_plan_says_so_beside_its_tokens(self):
        # Round 9 (ai): one question took Codex from 55k to 124k tokens, with
        # no dollar figure and no word on what that means. Codex reports no
        # cost: on a ChatGPT plan the tokens count toward its limits, and the
        # line says so (Steed never estimates a price).
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        for tokens, cached in ((17706, 13696), (18193, 13696), (18677, 13696)):
            self.service.store.record_event(
                task,
                "agent.usage",
                {
                    "input_tokens": tokens,
                    "cached_tokens": cached,
                    "agent": "Codex",
                    "billing": "chatgpt_plan",
                },
            )
        self.service.changed.emit()
        self.wait_for(
            lambda: (
                self.value(sidebar, "$('usage-text').textContent")
                == "This chat: 55k tokens on your ChatGPT plan"
            )
        )
        self.click(sidebar, "usage")
        self.wait_for(lambda: self.value(sidebar, "!$('usage-more').hidden"))
        detail = self.value(sidebar, "$('usage-detail').textContent")
        self.assertIn("55k tokens so far, on your ChatGPT plan", detail)
        self.assertIn(
            "count toward its usage limits, with no price per question", detail
        )
        self.assertNotIn(
            "$", detail + self.value(sidebar, "$('usage-text').textContent")
        )
        self.assertIn("its usage limits", self.value(sidebar, "$('usage').title"))
        # Nothing to ask before: no cost is reported to pass.
        self.assertTrue(self.value(sidebar, "$('usage-ask').hidden"))

    def test_the_message_box_grows_only_with_its_text(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active && innerWidth > 0"))
        # In whole pixels: the box can measure 220.00003 (it did with main's
        # page too, now and then).
        box = "Math.round(composer.getBoundingClientRect().height)"
        # Sized when the panel had no width yet, it fits again once it has.
        self.wait_for(lambda: self.value(sidebar, f"{box} < 60"))
        self.value(
            sidebar,
            "composer.style.height = '220px'; dispatchEvent(new Event('resize')); true",
        )
        self.wait_for(lambda: self.value(sidebar, f"{box} < 60"))
        # It grows with what you type, up to its cap; the chat keeps the rest.
        self.input(sidebar, "line\n" * 30)
        self.assertEqual(self.value(sidebar, box), 220)
        self.input(sidebar, "")
        self.wait_for(lambda: self.value(sidebar, f"{box} < 60"))

    def test_the_chats_model_is_by_the_message_box(self):
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        self.connect_task(sidebar)
        pick = "document.getElementById('chat-model')"
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertTrue(self.value(sidebar, f"{pick}.hidden"))  # Not Steed's chat.
        with (
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="sonnet", create=True),
            patch.object(providers, "set_chat_model", create=True) as change,
        ):
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, f"!{pick}.hidden"))
            self.assertEqual(self.value(sidebar, f"{pick}.value"), "sonnet")
            self.assertIn("Sonnet", self.value(sidebar, f"{pick}.title"))
            self.value(
                sidebar,
                f"{pick}.value = 'haiku'; {pick}.dispatchEvent(new Event('change')); true",
            )
            self.wait_for(lambda: change.called)
        change.assert_called_once_with(sidebar.state["task_id"], "haiku")

    def test_the_agent_and_model_lists_are_steeds_own(self):
        # Round 14 (design): the panel's agent, model and spending lists were
        # the desktop's own (bright OS blue, square) in the glass sidebar.
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        with (
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="sonnet", create=True),
            patch.object(providers, "set_chat_model", create=True) as change,
        ):
            sidebar.refresh()
            pick = "document.getElementById('chat-model')"
            self.wait_for(lambda: self.value(sidebar, f"!{pick}.hidden"))
            self.assertEqual(
                self.value(
                    sidebar,
                    "[...document.querySelectorAll('select')]"
                    ".filter(s => !s.classList.contains('steed-enhanced'))"
                    ".map(s => s.id)",
                ),
                [],
            )
            control = f"window.steedControls.controlOf({pick})"
            self.assertEqual(
                self.value(sidebar, f"{control}.getAttribute('role')"), "combobox"
            )
            self.assertEqual(self.value(sidebar, f"{control}.textContent"), "Sonnet")
            # Opened: each model by name, with what it is for under it.
            self.value(sidebar, f"{control}.click(); true")
            listbox = "document.querySelector('.steed-list')"
            self.wait_for(lambda: self.value(sidebar, f"!!{listbox}"))
            rows = dict(
                self.value(
                    sidebar,
                    f"[...{listbox}.querySelectorAll('[role=option]')].map(r =>"
                    " [r.querySelector('.steed-list-title').textContent,"
                    " r.querySelector('.steed-list-detail')?.textContent || ''])",
                )
            )
            self.assertIn("Haiku", rows)
            self.assertTrue(rows["Haiku"])
            self.value(
                sidebar,
                f"[...{listbox}.querySelectorAll('[role=option]')].find(r =>"
                " r.querySelector('.steed-list-title').textContent === 'Haiku')"
                ".click(); true",
            )
            self.wait_for(lambda: change.called)
        change.assert_called_once_with(sidebar.state["task_id"], "haiku")

    def test_choosing_the_chats_agent_or_model_hands_typing_to_the_message_box(
        self,
    ):
        # Round 10 (ai): typed straight after switching to Codex, the words
        # went to the list by the message box, which kept the keyboard.
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        with (
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="sonnet", create=True),
            patch.object(sidebar, "set_chat_model") as chosen,
        ):
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, "!$('chat-model').disabled"))
            self.value(
                sidebar,
                "$('chat-model').focus(); $('chat-model').value = 'haiku';"
                " $('chat-model').dispatchEvent(new Event('change')); true",
            )
            self.wait_for(lambda: chosen.called)
            self.assertTrue(self.value(sidebar, "document.activeElement === composer"))
            # The agent list: Steed hands the keyboard over once the new chat
            # is there (AgentSidebar.switch_agent), past the question it asks.
            self.value(sidebar, "$('chat-agent').focus(); true")
            sidebar.focus_composer()
            self.wait_for(
                lambda: self.value(sidebar, "document.activeElement === composer")
            )

    def test_the_message_box_stays_put_and_keeps_your_text_as_a_chat_starts(self):
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        top = "Math.round(composer.getBoundingClientRect().top)"
        with (
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="sonnet", create=True),
        ):
            # Starting: the chat's model is shown already (not yet to change),
            # so the box doesn't jump up under your pointer when it is ready.
            self.service.external_connection(task, False)
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, "!state.active"))
            pick = "document.getElementById('chat-model')"
            self.assertEqual(
                self.value(sidebar, f"[{pick}.hidden, {pick}.disabled]"), [False, True]
            )
            # Measured once the window has settled (a new window's panel can
            # still move a pixel or two as it finishes laying out).
            seen = [(self.value(sidebar, top), time.monotonic())]

            def settled():
                now = self.value(sidebar, top)
                if now != seen[-1][0]:
                    seen.append((now, time.monotonic()))
                return time.monotonic() - seen[-1][1] >= 0.4

            self.wait_for(settled)
            starting = seen[-1][0]
            self.service.external_connection(task, True)
            sidebar.refresh()
            self.wait_for(lambda: self.value(sidebar, "state.active"))
            self.assertFalse(self.value(sidebar, f"{pick}.disabled"))
            self.assertEqual(self.value(sidebar, top), starting)
        # A click in the box, beside its lists, types in it.
        window.tabs[window.current_tab_index].setFocus()
        self.value(
            sidebar,
            "document.querySelector('.composer-box').dispatchEvent("
            "new MouseEvent('click', {bubbles: true})); true",
        )
        self.assertTrue(self.value(sidebar, "document.activeElement === composer"))
        # Another agent for the chat: a new chat, and what you typed while it
        # started comes along with what it had before.
        self.input(sidebar, "Plan my trip")
        self.value(
            sidebar,
            "carryTo = 'claude'; composer.value = 'Plan my trip to Oslo';"
            " const next = structuredClone(state); next.context += 1;"
            " next.chat_agent = 'claude'; next.draft = ''; next.draft_version = 0;"
            " window.steedUI.render(next);"
            " const later = structuredClone(next); later.draft = 'Plan my trip';"
            " later.draft_version = 1; window.steedUI.render(later); true",
        )
        self.assertEqual(self.value(sidebar, "composer.value"), "Plan my trip to Oslo")

    def test_the_chats_agent_and_model_are_shown_whole_by_the_message_box(self):
        # In the panel's own width: "Co…" and "Codex's default (G…" before,
        # then the model on a row of its own (a taller box for Codex).
        window, sidebar = self.loaded()
        providers = window.profile_manager.registry.agent_providers
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        with (
            patch.object(sidebar, "chat_agent", return_value="codex"),
            patch.object(providers, "chat_model", return_value="", create=True),
            patch.object(
                sidebar,
                "_model_options",
                return_value=[
                    ("", "GPT-6.1 Terra (default)"),
                    ("gpt-6.2-sol", "GPT-6.2-Sol"),
                ],
            ),
        ):
            sidebar.refresh()
            pick = "document.getElementById('chat-model')"
            self.wait_for(lambda: self.value(sidebar, f"!{pick}.hidden"))
            # Measured on each list's control (Steed's glass list, controls.js).
            fits = """(id => { const b = window.steedControls.controlOf(document.getElementById(id));
              const t = b && b.querySelector('.steed-select-text');
              return !!t && b.offsetWidth > 0 && t.textContent.length > 0
                && t.scrollWidth <= t.clientWidth + 1; })"""
            self.wait_for(lambda: self.value(sidebar, f"{fits}('chat-agent')"))
            self.wait_for(lambda: self.value(sidebar, f"{fits}('chat-model')"))
            # One row: the agent, its model and Send, as for Claude Code.
            row = """['chat-agent', 'chat-model', 'send'].map(id => {
              const e = document.getElementById(id);
              const box = (window.steedControls.controlOf(e) || e).getBoundingClientRect();
              return Math.round(box.top + box.height / 2); })"""
            middles = self.value(sidebar, row)
            self.assertLessEqual(max(middles) - min(middles), 2, middles)
        # Claude Code's default beside "Claude Code" read "Claude Code'…"
        # (round 9 walk): it says Default, whole, and its full name when
        # pointed at.
        with (
            patch.object(sidebar, "chat_agent", return_value="claude"),
            patch.object(providers, "chat_model", return_value="", create=True),
            patch.object(
                sidebar,
                "_model_options",
                return_value=[
                    ("", "Claude Code's default"),
                    ("opus", "Opus"),
                    ("sonnet", "Sonnet"),
                ],
            ),
        ):
            sidebar.refresh()
            self.wait_for(
                lambda: (
                    self.value(sidebar, f"{pick}.selectedOptions[0]?.text") == "Default"
                )
            )
            self.wait_for(lambda: self.value(sidebar, f"{fits}('chat-model')"))
            self.assertIn("Claude Code's default", self.value(sidebar, f"{pick}.title"))
            middles = self.value(sidebar, row)
            self.assertLessEqual(max(middles) - min(middles), 2, middles)
        # A model name longer than the row has room for is shortened on it
        # (whole when pointed at), not put on a row of its own.
        with (
            patch.object(sidebar, "chat_agent", return_value="codex"),
            patch.object(providers, "chat_model", return_value="", create=True),
            patch.object(
                sidebar,
                "_model_options",
                return_value=[
                    ("", "gpt-6.1-terra-experimental-long-context-preview (default)"),
                    ("gpt-6.2-sol", "GPT-6.2-Sol"),
                ],
            ),
        ):
            sidebar.refresh()
            self.wait_for(
                lambda: self.value(
                    sidebar, "$('chat-model').title.includes('long-context-preview')"
                )
            )
            middles = self.value(sidebar, row)
            self.assertLessEqual(max(middles) - min(middles), 2, middles)

    def test_long_agent_and_model_names_are_shown_whole(self):
        window, sidebar = self.loaded()
        agents = [("codex", "Codex"), ("acp:gemini", "Gemini CLI on this computer")]
        with (
            patch.object(sidebar, "_agent_choices", return_value=agents),
            patch.object(
                sidebar,
                "_model_options",
                return_value=[
                    ("", "Gemini CLI's default (gemini-3.5)"),
                    ("gemini-3.5-flash", "gemini-3.5-flash"),
                ],
            ),
        ):
            sidebar.set_agent("acp:gemini")
            self.wait_for(
                lambda: self.value(sidebar, "state.new_agent === 'acp:gemini'")
            )
            # Measured on each list's control (Steed's glass list, controls.js).
            fits = """(id => { const b = window.steedControls.controlOf(document.getElementById(id));
              const t = b && b.querySelector('.steed-select-text');
              return !!t && b.offsetWidth > 0 && t.textContent.length > 0
                && t.scrollWidth <= t.clientWidth + 1; })"""
            self.wait_for(lambda: self.value(sidebar, f"{fits}('welcome-agent')"))
            self.wait_for(lambda: self.value(sidebar, f"{fits}('welcome-model')"))
            # And on hover, whatever the width: the select and each option.
            self.assertEqual(
                self.value(
                    sidebar,
                    "[document.getElementById('welcome-agent').title,"
                    " document.getElementById('welcome-model').title,"
                    " document.getElementById('welcome-agent').options[1].title]",
                ),
                [
                    "Agent: Gemini CLI on this computer",
                    "Model: Gemini CLI's default (gemini-3.5)",
                    "Gemini CLI on this computer",
                ],
            )
        self.assertLessEqual(sidebar.width(), 400)

    def test_onboarding_real_bridge_and_collapsed_settings(self):
        _, sidebar = self.loaded()
        self.assertTrue(
            self.value(sidebar, "!document.getElementById('welcome').hidden")
        )
        self.assertTrue(
            self.value(sidebar, "document.getElementById('conversation').hidden")
        )
        # Round 14 (design): no "Settings and tools" in the sidebar; they
        # are in Settings → Agents, a click away in the chat's ⋯.
        self.assertIsNone(self.value(sidebar, "document.getElementById('options')"))
        with patch.object(sidebar, "start_chat") as start:
            self.click(sidebar, "welcome-start")
            self.wait_for(lambda: start.called)
            self.assertEqual(start.call_count, 1)

    def test_the_chats_menu_has_its_tools_and_settings(self):
        # Round 14 (both design reviews): "Settings and tools" in the sidebar
        # read like a debug console (status lines, a dense admin list). The
        # sidebar is for the conversation: the chat's tools are in its ⋯ and
        # Settings… opens Settings → Agents at New chats.
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertIsNone(self.value(sidebar, "document.getElementById('options')"))
        self.assertFalse(self.value(sidebar, "$('chat-more').hidden"))
        self.assertEqual(
            self.value(
                sidebar,
                "[...document.querySelectorAll('.chat-more-menu button')]"
                ".filter(b => !b.hidden).map(b => b.textContent)",
            ),
            [
                "Give tab control…",
                "What it may do…",
                "Approvals and steps",
                "Task files",
                "Receipts",
                "Open chats in a tab",
                "Clear chat",
                "Stop chat",
                "Settings…",
            ],
        )
        with patch.object(window, "_open_settings") as opened:
            self.value(sidebar, "$('chat-more').open = true; true")
            self.click(sidebar, "chat-settings")
            self.wait_for(lambda: opened.called)
        self.assertEqual(opened.call_args.args, ("agents",))
        self.assertEqual(opened.call_args.kwargs, {"intent": "find:new_chat_agent"})
        self.assertFalse(self.value(sidebar, "$('chat-more').open"))
        with patch.object(sidebar, "open_details") as details:
            self.click(sidebar, "permissions")
            self.wait_for(lambda: details.called)
        details.assert_called_once_with("Permissions")
        self.assertEqual(sidebar.state["task_id"], task)

    def test_chat_tools_say_what_they_do_when_pointed_at(self):
        _, sidebar = self.loaded()
        for button, words in (
            ("delegate", "use your tab"),
            ("receipts", "connected apps"),
            ("permissions", "allowed"),
            ("files", "Files"),
        ):
            with self.subTest(button=button):
                self.assertIn(words, self.value(sidebar, f"$('{button}').title || ''"))

    def test_the_chats_buttons_are_plain_and_readable_in_the_panels_width(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        # Something said, right under the chat's card (its menu lies over it).
        self.service.messages.post_user(task, "Plan a trip to the coast " * 4)
        sidebar.refresh()
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.wait_for(
            lambda: self.value(sidebar, "!!document.querySelector('.message')")
        )
        sidebar.state["can_delegate"] = True  # Give tab control… shows too.
        self.value(sidebar, f"window.steedUI.render({json.dumps(sidebar.state)}); true")
        window.resizeDocks([sidebar], [300], Qt.Orientation.Horizontal)
        self.wait_for(lambda: self.value(sidebar, "innerWidth <= 320"))
        # No row of its own under the message box (round 12, ai: the sidebar
        # was busy): Give tab control… and Stop chat are in the ⋯ at the top
        # right of the chat's card, and "@ adds a tab" is said in the empty
        # box.
        self.assertIsNone(
            self.value(sidebar, "document.querySelector('#compose .task-actions')")
        )
        self.assertTrue(
            self.value(sidebar, "composer.placeholder").endswith("(@ adds a tab)")
        )
        found = self.value(
            sidebar,
            """(() => {
              const more = $('chat-more'), shut = more.querySelector('.chat-more-menu');
              const closed = shut.getBoundingClientRect().height;
              more.querySelector('summary').click();
              const shown = [...more.querySelectorAll('.chat-more-menu button')].filter(e => !e.hidden);
              const menu = shut.getBoundingClientRect();
              return {more: !more.hidden, closed, open: more.open,
                      words: shown.map(e => e.textContent),
                      sizes: shown.map(e => parseFloat(getComputedStyle(e).fontSize)),
                      lines: shown.map(e => Math.round(e.getBoundingClientRect().height
                        / (parseFloat(getComputedStyle(e).lineHeight) || 16) - 0.3)),
                      // In the panel, whole: nothing cut off at either side.
                      inside: menu.left >= 0 && menu.right <= innerWidth && menu.top >= 0,
                      // Over the chat below it, not under it: each item is
                      // what a click there reaches.
                      onTop: shown.every(e => { const r = e.getBoundingClientRect();
                        return e.contains(document.elementFromPoint(r.left + 8, r.top + r.height / 2)); })};
            })()""",
        )
        self.assertTrue(found["more"], found)
        self.assertEqual(found["closed"], 0, found)  # Folded until opened.
        self.assertTrue(found["open"], found)
        self.assertEqual(
            found["words"],
            [
                "Give tab control…",
                "What it may do…",
                "Approvals and steps",
                "Task files",
                "Receipts",
                "Open chats in a tab",
                "Clear chat",
                "Stop chat",
                "Settings…",
            ],
        )
        self.assertTrue(all(size >= 12 for size in found["sizes"]), found)
        self.assertEqual(found["lines"], [1] * 9, found)
        self.assertTrue(found["inside"], found)
        self.assertTrue(found["onTop"], found)
        # Choosing one does it and folds the menu; Escape folds it too.
        with patch.object(sidebar, "delegate_tabs") as delegate:
            self.value(sidebar, "$('delegate').click(); true")
            self.wait_for(lambda: delegate.called)
        self.assertFalse(self.value(sidebar, "$('chat-more').open"))
        self.value(sidebar, "$('chat-more').open = true; true")
        self.value(
            sidebar,
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); true",
        )
        self.assertFalse(self.value(sidebar, "$('chat-more').open"))
        # An ended chat's way on says what it does.
        self.assertEqual(
            self.value(sidebar, "$('recover').textContent"), "Carry on in another chat…"
        )
        # The menu says what the tab is: the sidebar, in a tab (under Agent
        # Settings now, which the command palette walks).
        from browser.menus.command_palette import menu_commands

        labels = [text for _path, text, _action in menu_commands(window._layout_menus)]
        self.assertIn("Agents in a tab", labels)
        self.assertNotIn("Agent Chat Tab", labels)
        # A shortcut you gave it under its old name keeps working.
        from browser.menus import shortcuts

        window.config.set("shortcuts", {"Agent Chat Tab": "Ctrl+Alt+J"})
        self.assertEqual(
            shortcuts.overrides(window.config), {"agents_in_a_tab": "Ctrl+Alt+J"}
        )

    def test_a_chat_connected_as_usual_has_a_one_line_card(self):
        # Round 12 (ai): the connection card, token line, chips, model picker,
        # "@ adds a tab", "Give tab control…" and "Stop chat" all at once.
        # Connected as usual, the card is its one line (the green dot says
        # connected, on hover too), its details folded until clicked.
        _, sidebar = self.loaded()
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertEqual(self.value(sidebar, "state.connection.label"), "Connected")
        self.assertEqual(
            self.value(
                sidebar,
                "[$('connection').hidden, $('activity-details').hidden,"
                " $('activity-dot').title]",
            ),
            [True, True, "Connected"],
        )
        # Its chevron keeps to the right, by the ⋯ (not beside the title).
        gap = self.value(
            sidebar,
            """(() => { const card = $('activity').getBoundingClientRect();
              const chevron = document.querySelector('#activity-toggle .chevron');
              return card.right - chevron.getBoundingClientRect().right; })()""",
        )
        self.assertLess(gap, 50, gap)
        # Anything out of the ordinary still says so beside the title.
        self.assertEqual(
            self.value(
                sidebar,
                """(() => { const next = structuredClone(state);
                  next.connection = {state: 'connecting', label: 'Connecting',
                                     tone: 'neutral'};
                  window.steedUI.render(next);
                  return [$('connection').hidden, $('connection').textContent]; })()""",
            ),
            [False, "Connecting"],
        )

    def test_start_failure_keeps_existing_connection_guidance_visible(self):
        _, sidebar = self.loaded()
        with patch.object(
            sidebar.providers,
            "new_chat",
            side_effect=RuntimeError("Install the optional MCP dependencies first."),
        ):
            self.click(sidebar, "welcome-start")
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    "document.getElementById('error').textContent.includes('MCP dependencies')",
                )
            )
        self.assertFalse(sidebar.state["usable"])
        self.assertEqual(self.service.store.list_tasks(), [])

    def test_real_bridge_send_shortcut_stream_literal_text_and_theme(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "Hello from HTML")
        self.click(sidebar, "send")
        self.wait_for(lambda: sidebar.draft == "")
        self.wait_for(lambda: self.value(sidebar, "composer.value === ''"))
        payload = '<img src="https://example.invalid/leak" onerror="window.injected=true"><script>window.injected=true</script>'
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="literal",
            text=payload,
            state="streaming",
        )
        self.wait_for(
            lambda: self.value(
                sidebar, "document.querySelectorAll('.message').length === 2"
            )
        )
        self.assertEqual(
            self.value(
                sidebar,
                "document.querySelector('.message.agent .message-body').textContent",
            ),
            payload,
        )
        self.assertEqual(
            self.value(
                sidebar,
                "document.querySelectorAll('#messages img, #messages script').length",
            ),
            0,
        )
        self.assertFalse(self.value(sidebar, "!!window.injected"))
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="literal",
            text=payload + " Finished",
            revision=1,
        )
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.querySelector('.message.agent .message-body').textContent.endsWith(' Finished')",
            )
        )
        self.assertEqual(
            self.value(sidebar, "document.querySelectorAll('.message.agent').length"), 1
        )
        self.input(sidebar, "Keyboard follow-up")
        self.value(sidebar, "composer.focus(); true")
        sidebar.surface.view.setFocus()
        QTest.keyClick(
            sidebar.surface.view.focusProxy(),
            Qt.Key.Key_Return,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.wait_for(lambda: len(self.service.messages.read(task)["messages"]) == 3)
        window.config.dark_mode = True
        window.apply_dark_mode()
        self.wait_for(
            lambda: self.value(
                sidebar, "document.documentElement.dataset.theme === 'dark'"
            )
        )
        self.assertEqual(self.service.store.grants(task), [])

    def test_real_selection_preserves_drafts_and_stale_commands_cannot_send(self):
        _, sidebar = self.loaded()
        first = self.connect_task(sidebar, "First task")
        second = self.connect_task(sidebar, "Second task")
        sidebar.select_task(first)
        self.wait_for(
            lambda: self.value(sidebar, f"state.task_id === {json.dumps(first)}")
        )
        self.input(sidebar, "First unsent draft")
        stale = {
            "context": sidebar.state["context"],
            "action": "send",
            "value": "Stale message",
            "version": 9,
        }
        self.value(
            sidebar,
            f"document.querySelector('.chat-row[data-id={json.dumps(second)}]').click(); true",
        )
        self.wait_for(lambda: sidebar.state["task_id"] == second)
        self.wait_for(
            lambda: self.value(sidebar, f"state.task_id === {json.dumps(second)}")
        )
        sidebar._on_command(stale)
        self.assertEqual(self.service.messages.read(second)["messages"], [])
        self.input(sidebar, "Second unsent draft")
        sidebar.select_task(first)
        self.wait_for(
            lambda: self.value(sidebar, "composer.value === 'First unsent draft'")
        )
        self.assertEqual(self.service.messages.read(first)["messages"], [])

    def test_the_chat_list_says_what_agents_used_so_far(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar)
        words = {
            "line": "Used today: Claude Code $0.74 · Codex 276k tokens on your "
            "ChatGPT plan\nThis month: Claude Code $3.10 · Codex 276k tokens on "
            "your ChatGPT plan",
            "detail": "Today: Claude Code $0.74 (688k tokens), Codex 276k tokens "
            "on your ChatGPT plan.",
        }
        with patch(
            "browser.agents.providers.agent_activity.spent_words", return_value=words
        ):
            sidebar._spent_cache = None
            sidebar._publish()
        self.wait_for(lambda: self.value(sidebar, "!$('spent').hidden"))
        self.assertEqual(
            self.value(
                sidebar,
                "[$('spent').textContent, $('spent').title]",
            ),
            [words["line"], words["detail"]],
        )
        # A line each: today, then this month.
        self.assertEqual(
            self.value(sidebar, "getComputedStyle($('spent')).whiteSpace"), "pre-line"
        )
        # Worked out again only now and then (it reads a month of records).
        with patch(
            "browser.agents.providers.agent_activity.spent_words", return_value={}
        ) as again:
            sidebar._publish()
        again.assert_not_called()

    def test_a_new_chat_offers_three_things_to_ask_about_the_page(self):
        # Round 14 (design): the empty chat was a wall of tips ("Here:…
        # Address bar:… On a page:…"). Three suggestions drawn from the page
        # you're on, one quiet line on @ and Ask Agent; clicking one asks it,
        # with the page.
        from PyQt6.QtCore import QUrl

        window, sidebar = self.loaded()
        tab = window.tabs[window.current_tab_index]
        tab.setHtml(
            "<title>Horse - Wikipedia</title><p>Horses run.</p>",
            QUrl("https://en.wikipedia.org/wiki/Horse"),
        )
        self.wait_for(lambda: tab.title() == "Horse - Wikipedia")
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        sidebar._publish()
        chips = "[...document.querySelectorAll('#suggestion-list .suggestion')].map(b => b.textContent)"
        self.wait_for(
            lambda: (
                self.value(sidebar, chips)
                == [
                    "Summarise this page",
                    "What's the main point?",
                    "Explain it simply",
                ]
            )
        )
        self.assertFalse(self.value(sidebar, "$('suggestions').hidden"))
        self.assertEqual(
            self.value(sidebar, "$('suggestions-about').textContent"),
            "About Horse - Wikipedia",
        )
        self.assertEqual(
            self.value(sidebar, "$('ways').textContent"),
            "Type @ to add a tab, or select words on a page and right-click for "
            "Ask agent ▸.",
        )
        # A shop's page: its price; a search: the best result.
        for address, title, first in (
            ("https://shop.example/products/kettle", "Steel kettle", "Find the price"),
            (
                "https://duckduckgo.com/?q=kettles",
                "kettles at DuckDuckGo",
                "Which result is best?",
            ),
        ):
            tab.setHtml(f"<title>{title}</title><p>x</p>", QUrl(address))
            self.wait_for(lambda t=title: tab.title() == t)
            sidebar._publish()
            self.wait_for(lambda f=first: self.value(sidebar, chips)[:1] == [f])
        # Round 9 (everyday, ai): Watches, Automations, Errands and Agent
        # Activity read as four overlapping ideas. A new chat says once what
        # each is for, in the Agents menu's own words, folded to one line
        # (the empty sidebar has the same).
        from browser.menus.menu_layout import TIPS

        also = self.value(
            sidebar,
            "[!$('also-box').hidden, $('also-box').open, $('also-heading').textContent,"
            " [...document.querySelectorAll('#also li')].map(li => li.textContent),"
            " [...document.querySelectorAll('#welcome-also li')].length]",
        )
        self.assertEqual(also[:3], [True, False, "What else agents do for you"])
        self.assertEqual(
            [line.split(":")[0] for line in also[3]],
            ["Watches", "Automations", "Agent activity", "Errands"],
        )
        for line, item in zip(
            also[3], ("watches", "automations", "agent_activity"), strict=False
        ):
            words = line.split(": ", 1)[1].rstrip(".")
            self.assertEqual(words[0].upper() + words[1:], TIPS[item])
        self.assertIn("watch a price, sum up your tabs", also[3][3])
        self.assertEqual(also[4], 4)
        # Clicking one asks it, with the page you're on.
        self.value(sidebar, "document.querySelector('.suggestion').click(); true")
        self.wait_for(lambda: self.service.messages.read(task)["messages"])
        (sent,) = self.service.messages.read(task)["messages"]
        self.assertTrue(sent["text"].startswith("Which result is best?"), sent["text"])
        self.assertIn("[Attached tab: kettles at DuckDuckGo", sent["text"])
        self.wait_for(lambda: self.value(sidebar, "$('suggestions').hidden"))

    def test_a_chat_started_from_welcome_opens_on_a_handshake_then_one_question(
        self,
    ):
        # Design review: when an agent connects from Welcome, a short
        # handshake card (the agent and Steed meeting), then the first
        # suggested question, instead of the usual three.
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.assertTrue(self.value(sidebar, "$('handshake').hidden"))
        with patch.object(sidebar, "chat_agent", return_value="codex"):
            with patch.object(
                sidebar, "_agent_choices", return_value=[("codex", "Codex")]
            ):
                sidebar.greet(task)
                self.wait_for(lambda: not self.value(sidebar, "$('handshake').hidden"))
                self.assertEqual(
                    self.value(sidebar, "$('handshake-text').textContent"),
                    "Codex is connected to Steed. Try this first:",
                )
                self.assertEqual(
                    self.value(sidebar, "$('handshake-initial').textContent"), "C"
                )
                self.assertTrue(self.value(sidebar, "$('suggestions').hidden"))
                self.assertFalse(self.value(sidebar, "$('handshake-ask').hidden"))
                # While it connects: the line between them runs, no question yet.
                self.value(
                    sidebar,
                    "(() => { window.connected = structuredClone(state);"
                    " const next = structuredClone(state); next.active = false;"
                    " window.steedUI.render(next); return true; })()",
                )
                self.assertEqual(
                    self.value(sidebar, "$('handshake-text').textContent"),
                    "Connecting Codex to Steed…",
                )
                self.assertTrue(self.value(sidebar, "$('handshake-ask').hidden"))
                self.value(sidebar, "window.steedUI.render(window.connected); true")
                self.wait_for(
                    lambda: not self.value(sidebar, "$('handshake-ask').hidden")
                )
                self.value(sidebar, "$('handshake-ask').click(); true")
                self.wait_for(lambda: self.service.messages.read(task)["messages"])
        (sent,) = self.service.messages.read(task)["messages"]
        self.assertEqual(sent["text"], "What can you do in Steed?")
        self.wait_for(lambda: self.value(sidebar, "$('handshake').hidden"))

    def test_the_header_is_one_row_and_no_column_empty_at_any_width(self):
        # Dragged to its widest (about 795 px), the sidebar took the agents
        # tab's two columns: its × wrapped under "Agents" and the left column
        # stood empty (walk, round 19). In the sidebar, chats fold behind
        # "Chats" at any width; a tab has the two columns only with chats.
        window, sidebar = self.loaded()
        window.resize(1400, 900)
        self.assertTrue(self.value(sidebar, "!!state.docked"))
        layout = """(() => {
          const shown = [...document.querySelectorAll('#rail .rail-head > *')]
            .filter(e => !e.hidden && e.offsetWidth > 0);
          const middles = shown.map(e => { const r = e.getBoundingClientRect();
            return Math.round(r.top + r.height / 2); });
          const rail = $('rail').getBoundingClientRect();
          return {rows: new Set(middles).size, shown: shown.map(e => e.id || e.className),
                  columns: getComputedStyle($('workspace')).gridTemplateColumns
                    .split(' ').length,
                  rail_rows: [...document.querySelectorAll('#tasks > *')]
                    .filter(e => e.offsetHeight > 0).length,
                  rail_height: Math.round(rail.height), width: innerWidth};
        })()"""

        def at(width):
            window.resizeDocks([sidebar], [width], Qt.Orientation.Horizontal)
            self.wait_for(lambda: abs(sidebar.width() - width) <= 2)
            QTest.qWait(150)
            return self.value(sidebar, layout)

        for chats in (False, True):
            if chats:
                self.connect_task(sidebar)
                self.wait_for(lambda: self.value(sidebar, "state.tasks.length > 0"))
            for width in (300, 340, 380, 460, 600, 760, 800):
                found = at(width)
                with self.subTest(chats=chats, width=width):
                    self.assertEqual(found["rows"], 1, found)
                    self.assertEqual(found["columns"], 1, found)
                    if chats:
                        self.assertIn("chats-toggle", found["shown"], found)
        # The chats in a tab: the list on the left, beside the chat.
        window._open_agent_tab()
        self.wait_for(lambda: self.value(sidebar, "!state.docked"))
        self.wait_for(lambda: self.value(sidebar, "innerWidth >= 900"))
        found = self.value(sidebar, layout)
        self.assertEqual((found["rows"], found["columns"]), (1, 2), found)
        self.assertGreaterEqual(found["rail_rows"], 1, found)
        # A tab with no chats to list has no empty column.
        self.value(
            sidebar,
            "const none = structuredClone(state); none.tasks = [];"
            " window.steedUI.render(none); true",
        )
        found = self.value(sidebar, layout)
        self.assertEqual((found["rows"], found["columns"]), (1, 1), found)

    def test_a_new_chats_question_has_room_above_the_ways_to_ask(self):
        # Round 9 (ai): with another chat going, the centred question took a
        # second line and ran into the left-aligned tips under it.
        window, sidebar = self.loaded()
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        window.resizeDocks([sidebar], [320], Qt.Orientation.Horizontal)
        self.wait_for(lambda: self.value(sidebar, "innerWidth <= 340"))
        self.value(
            sidebar,
            "const next = structuredClone(state); next.others_live = 1;"
            " window.steedUI.render(next); true",
        )
        self.wait_for(lambda: self.value(sidebar, "!$('others-note').hidden"))
        found = self.value(
            sidebar,
            """(() => {
              const box = id => $(id).getBoundingClientRect();
              const question = box('empty-chat'), note = box('others-note');
              const ways = box('ways'), compose = box('compose');
              return {question: [question.left, question.top, question.bottom],
                      note: [note.left, note.top, note.bottom],
                      ways: [ways.left, ways.top, ways.bottom],
                      compose: compose.top,
                      align: getComputedStyle($('empty-chat')).textAlign,
                      note_text: $('others-note').textContent,
                      question_text: $('empty-chat').textContent};
            })()""",
        )
        # The question, then what became of your other chat, then the ways to
        # ask, each under the one before with room between, in one column.
        self.assertEqual(found["question_text"], "What would you like to work on?")
        self.assertEqual(
            found["note_text"], "Your other chat keeps going in the chat list."
        )
        self.assertLessEqual(found["question"][2], found["note"][1], found)
        self.assertGreaterEqual(found["ways"][1] - found["note"][2], 8, found)
        self.assertLessEqual(abs(found["question"][0] - found["ways"][0]), 1, found)
        self.assertLessEqual(abs(found["note"][0] - found["ways"][0]), 1, found)
        self.assertIn(found["align"], ("left", "start"))
        # All of it above the message box.
        self.assertLessEqual(found["ways"][2], found["compose"], found)
        # Sending the first message: the bubble shows, the ways go at once.
        self.value(
            sidebar,
            "composer.value = 'How fast can a horse run?'; send(); true",
        )
        self.wait_for(lambda: self.value(sidebar, "$('intro').hidden"))

    def test_the_chat_list_says_what_a_green_dot_means(self):
        _, sidebar = self.loaded()
        first = self.connect_task(sidebar, "Codex: Kettles")
        second = self.connect_task(sidebar, "Claude Code: Horses")
        base = {
            "queue": [],
            "requests": {},
            "agent": "Agent",
            "agent_key": "codex",
            "ready": True,
            "seen": set(),
            "items": {},
            "model": None,
            "fresh": False,
            "held": False,
            "driver": SimpleNamespace(model=None),
        }
        chats = {
            first: {**base, "current": None, "activity": "ready"},
            second: {**base, "current": {"message_id": "m1"}, "activity": "replying"},
        }
        with patch.object(sidebar.providers, "chats", chats):
            sidebar.refresh()
        working = {c["id"]: c["working"] for c in sidebar.state["tasks"]}
        self.assertEqual(working, {first: False, second: True})
        self.wait_for(
            lambda: self.value(
                sidebar,
                f"!!document.querySelector('.chat-row[data-id={json.dumps(second)}]')",
            )
        )
        rows = self.value(
            sidebar,
            """[...document.querySelectorAll('.chat-row')].map(row =>
              [row.querySelector('.chat-meta').textContent, row.title])""",
        )
        # In words beside the dot: open (costing nothing until you send a
        # message) or working (replying now); hovering says so in full.
        self.assertEqual(
            sorted(rows),
            [
                [
                    "Claude Code, just now, working",
                    "Working: Claude Code is replying in this chat now.",
                ],
                [
                    "Codex, just now, open",
                    "Open: Codex is connected and waiting for your next message. "
                    "It uses nothing until you send one.",
                ],
            ],
        )

    def test_late_state_does_not_overwrite_newer_typing(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "Original")
        self.value(
            sidebar,
            "const old = structuredClone(state); composer.value = 'Newer typing'; draftVersion += 2; window.steedUI.render(old); true",
        )
        self.assertEqual(self.value(sidebar, "composer.value"), "Newer typing")

    def test_activity_model_and_unsafe_mode_are_visible_in_html(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        with (
            patch.object(
                sidebar.providers,
                "model_info",
                return_value={
                    "model": "confirmed-runtime-model",
                    "provider": "Synthetic",
                    "live": True,
                    "source": "thread",
                },
            ),
            patch.object(
                sidebar.providers,
                "activity",
                return_value={"state": "working", "queued": 1},
            ),
        ):
            sidebar.refresh()
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    "document.getElementById('running-model').textContent.includes('confirmed-runtime-model') && !document.getElementById('progress').hidden",
                )
            )
            self.assertIn(
                "1 follow-up",
                self.value(
                    sidebar, "document.getElementById('activity-hint').textContent"
                ),
            )
        self.command("grant.request", task_id=task, scope={"actions": ["artifact"]})
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!document.getElementById('pending').hidden",
            )
        )
        self.service.set_auto_approval(True)
        self.wait_for(
            lambda: self.value(sidebar, "!document.getElementById('unsafe').hidden")
        )
        self.service.set_auto_approval(False)
        self.wait_for(
            lambda: self.value(sidebar, "document.getElementById('unsafe').hidden")
        )

    def test_enter_while_the_chat_connects_sends_once_it_is(self):
        # Round 10 (ai): typed straight after switching to Codex, while it
        # connected: nothing went, and the words were lost.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.service.external_connection(task, False)

        def starting(*args, **kwargs):
            return {"state": "connecting", "label": "Connecting", "tone": "neutral"}

        with patch(
            "browser.agents.chat.agent_sidebar.connection_state", side_effect=starting
        ):
            sidebar.refresh()
            self.wait_for(
                lambda: self.value(
                    sidebar, "!state.active && state.connection.state === 'connecting'"
                )
            )
            self.assertFalse(self.value(sidebar, "$('send').disabled"))
            self.input(sidebar, "Plan my trip")
            self.value(
                sidebar,
                "composer.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'}));"
                " true",
            )
            self.wait_for(lambda: sidebar._held_sends.get(task))
            # It shows as sending, out of the box, and stays so.
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    "composer.value === '' && !!document.querySelector('.message.sending')",
                )
            )
            sidebar.refresh()
            self.assertEqual(self.value(sidebar, "composer.value"), "")
            self.assertEqual(self.service.messages.read(task)["messages"], [])
        self.service.external_connection(task, True)
        sidebar.refresh()
        self.wait_for(
            lambda: (
                [m["text"] for m in self.service.messages.read(task)["messages"]]
                == ["Plan my trip"]
            )
        )
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!document.querySelector('.message.sending') && composer.value === ''",
            )
        )
        self.assertEqual(sidebar._held_sends, {})

    def test_send_is_once_until_acknowledged_and_failure_keeps_text(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "One intentional message")
        self.value(sidebar, "send(); send(); true")
        self.wait_for(lambda: sidebar.draft == "")
        self.wait_for(lambda: self.value(sidebar, "!pendingSend"))
        self.assertEqual(len(self.service.messages.read(task)["messages"]), 1)
        self.input(sidebar, "é" * 4097)
        self.click(sidebar, "send")
        self.wait_for(
            lambda: self.value(
                sidebar, "!document.getElementById('error').hidden && !pendingSend"
            )
        )
        self.assertEqual(self.value(sidebar, "composer.value"), "é" * 4097)
        self.assertEqual(len(self.service.messages.read(task)["messages"]), 1)

    def test_what_you_send_shows_at_once_with_sending_until_the_chat_has_it(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "Is the Sony or the Bose better for flights?")
        # Steed is slow to take it (a page to read, a busy machine): the
        # message is in the chat anyway, saying it is on its way.
        with patch.object(sidebar, "send_message") as held:
            shown = self.value(
                sidebar,
                """send(); [
                  document.querySelector('.message.user.sending .typed')?.textContent,
                  document.querySelector('.message.user.sending .message-state')?.textContent,
                  $('activity-title').textContent, !$('progress').hidden,
                  $('empty-chat').hidden, composer.value]""",
            )
            self.wait_for(lambda: held.called)
        self.assertEqual(
            shown,
            [
                "Is the Sony or the Bose better for flights?",
                "Sending…",
                "Sending…",
                True,
                True,
                "",
            ],
        )
        # A later state from Steed, before it has the message, keeps it there.
        sidebar._publish()
        self.wait_for(
            lambda: self.value(sidebar, "!!document.querySelector('.message.sending')")
        )
        # Once the chat has it, it is the chat's own message, once.
        self.assertTrue(
            sidebar._send_now("Is the Sony or the Bose better for flights?")
        )
        self.wait_for(lambda: len(self.service.messages.read(task)["messages"]) == 1)
        self.wait_for(
            lambda: (
                self.value(
                    sidebar,
                    "[document.querySelectorAll('.message.user').length,"
                    " !!document.querySelector('.message.sending'), !pendingSend]",
                )
                == [1, False, True]
            )
        )

    def test_private_browsing_offers_no_agent_model_or_other_way_to_chat(self):
        window, sidebar = self.loaded()
        agents = [("codex", "Codex"), ("claude", "Claude Code")]
        shown = """[...document.querySelectorAll(
            '#welcome-start-row, #welcome-model-row, #more-ways, #continue-session,'
            + ' #welcome-note, #new-chat')]
            .filter(node => node.offsetParent !== null).map(node => node.id)"""
        with patch.object(sidebar, "_agent_choices", return_value=agents):
            sidebar._publish()
            self.wait_for(lambda: self.value(sidebar, "state.agents.length === 2"))
            # A regular profile offers them all.
            self.assertEqual(
                set(self.value(sidebar, shown)),
                {
                    "welcome-start-row",
                    "welcome-model-row",
                    "more-ways",
                    "continue-session",
                    "welcome-note",
                    "new-chat",
                },
            )
            window._switch_to_profile("search")
            self.wait_for(lambda: self.value(sidebar, "state.private"))
            sidebar._publish()
            # Incognito says chats are off, and offers nothing that starts one.
            self.wait_for(
                lambda: self.value(
                    sidebar, "!document.getElementById('welcome').hidden"
                )
            )
            self.assertIn(
                "off in private browsing",
                self.value(sidebar, "$('welcome-copy').textContent"),
            )
            self.assertEqual(self.value(sidebar, shown), [])
            self.assertEqual(sidebar.state["agents"], [])

    def test_private_transition_covers_pixels_then_scrubs_html_and_commands(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.send_message(task, "Private-transition canary")
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.getElementById('messages').textContent.includes('canary')",
            )
        )
        self.input(sidebar, "Unsent canary")
        old_context = sidebar.state["context"]
        window._switch_to_profile("search")
        self.assertIs(sidebar.surface.stack.currentWidget(), sidebar.surface.fallback)
        self.assertEqual(sidebar.draft, "")
        self.wait_for(
            lambda: self.value(
                sidebar,
                "state.private && !document.body.textContent.includes('canary') && composer.value === ''",
            )
        )
        sidebar._on_command(
            {
                "context": old_context,
                "action": "send",
                "value": "Never send",
                "version": 100,
            }
        )
        self.assertEqual(len(self.service.messages.read(task)["messages"]), 1)
        self.assertEqual(sidebar.state["tasks"], [])

    def test_dedicated_profile_no_navigation_network_or_arbitrary_commands(self):
        _, sidebar = self.loaded()
        self.assertTrue(sidebar.surface.profile.isOffTheRecord())
        self.assertIsNot(sidebar.surface.profile, self.profile)
        for url in (
            "https://example.invalid/",
            "file:///etc/passwd",
            "data:text/html,untrusted",
            "steed:newtab",
        ):
            self.assertFalse(
                sidebar.surface.page.acceptNavigationRequest(QUrl(url), 0, True)
            )
        with patch.object(sidebar, "start_chat") as start:
            for raw in (
                "not json",
                "[]",
                json.dumps(
                    {
                        "generation": "old",
                        "context": sidebar.state["context"],
                        "action": "new_chat",
                    }
                ),
                json.dumps(
                    {
                        "generation": sidebar.surface.generation,
                        "context": sidebar.state["context"],
                        "action": "new_chat",
                        "extra": "reject",
                    }
                ),
                json.dumps(
                    {
                        "generation": sidebar.surface.generation,
                        "context": sidebar.state["context"],
                        "action": ["new_chat"],
                    }
                ),
            ):
                sidebar.surface._dispatch(raw)
            start.assert_not_called()
        self.value(
            sidebar,
            "fetch('http://127.0.0.1:1/forbidden').then(() => window.fetchResult = 'allowed').catch(() => window.fetchResult = 'blocked'); true",
        )
        self.wait_for(lambda: self.value(sidebar, "window.fetchResult === 'blocked'"))

    def test_interface_failure_reload_preserves_draft_without_replaying_send(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "Recoverable unsent text")
        old_generation = sidebar.surface.generation
        sidebar.surface._failed()
        self.assertFalse(sidebar.surface.ready)
        self.assertIs(sidebar.surface.stack.currentWidget(), sidebar.surface.fallback)
        sidebar.surface.reload()
        self.wait_for(lambda: sidebar.surface.ready)
        self.wait_for(
            lambda: self.value(sidebar, "composer.value === 'Recoverable unsent text'")
        )
        self.assertNotEqual(sidebar.surface.generation, old_generation)
        self.assertEqual(self.service.messages.read(task)["messages"], [])
        self.assertEqual(self.service.store.grants(task), [])

    def test_same_html_page_moves_between_sidebar_and_tab(self):
        window, sidebar = self.loaded()
        page = sidebar.surface.page
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.input(sidebar, "Keep this draft")
        # In the chat's ⋯ (round 14: out of the sidebar's Settings and tools).
        self.assertFalse(self.value(sidebar, "$('open-tab').hidden"))
        self.click(sidebar, "open-tab")
        self.wait_for(lambda: window.agent_tab is not None)
        self.assertIs(sidebar.surface.page, page)
        self.wait_for(lambda: not self.value(sidebar, "$('show-sidebar').hidden"))
        self.assertTrue(self.value(sidebar, "$('open-tab').hidden"))
        # Asking the agent from elsewhere keeps the chats in their tab and
        # goes there; the tab is not closed for the sidebar.
        tab = window.agent_tab
        window._switch_tab(0)
        self.assertIsNot(window.tabs[window.current_tab_index], tab)
        self.assertEqual(window.agent_message("About this page"), task)
        self.assertIs(window.agent_tab, tab)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertFalse(sidebar.isFloating())
        self.assertEqual(sidebar.draft, "About this page")
        self.input(sidebar, "Keep this draft")
        # Asking for the sidebar moves them there, and says so.
        self.click(sidebar, "show-sidebar")
        self.wait_for(lambda: window.agent_tab is None)
        self.assertIn("moved from their tab", window.status_bar.currentMessage())
        self.assertIs(sidebar.surface.page, page)
        self.assertEqual(sidebar.draft, "Keep this draft")
        self.assertEqual(sidebar.state["task_id"], task)

    def test_the_empty_message_box_says_plainly_what_it_is_for(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        name = self.value(sidebar, "state.agent_name")
        self.assertEqual(
            self.value(sidebar, "composer.placeholder"),
            f"Message {name}… (@ adds a tab)",
        )
        # Not connected yet (a chat starting, or its agent gone): the box
        # still says plainly what it is for.
        self.assertEqual(
            self.value(
                sidebar,
                "(() => { const away = structuredClone(state); away.active = false;"
                " window.steedUI.render(away); return composer.placeholder; })()",
            ),
            f"Message {name}… (@ adds a tab)",
        )

    def test_escape_or_a_click_elsewhere_closes_the_chat_list(self):
        _, sidebar = self.loaded()
        self.connect_task(sidebar, "Codex: Plan a trip")
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        opened = "document.getElementById('workspace').classList.contains('chats-open')"
        self.click(sidebar, "chats-toggle")
        self.wait_for(lambda: self.value(sidebar, opened))
        # Escape closes it, as it closes any dropdown, and the keyboard is
        # back on its button.
        sidebar.surface.view.setFocus()
        QTest.keyClick(sidebar.surface.view.focusProxy(), Qt.Key.Key_Escape)
        self.wait_for(lambda: not self.value(sidebar, opened))
        self.assertEqual(
            self.value(sidebar, "document.activeElement.id"), "chats-toggle"
        )
        # A click in the conversation under it closes it too.
        self.click(sidebar, "chats-toggle")
        self.wait_for(lambda: self.value(sidebar, opened))
        self.value(
            sidebar,
            "$('messages').dispatchEvent(new PointerEvent('pointerdown',"
            " {bubbles: true})); true",
        )
        self.wait_for(lambda: not self.value(sidebar, opened))
        # A click in the list itself keeps it open.
        self.click(sidebar, "chats-toggle")
        self.wait_for(lambda: self.value(sidebar, opened))
        self.value(
            sidebar,
            "$('tasks').dispatchEvent(new PointerEvent('pointerdown',"
            " {bubbles: true})); true",
        )
        self.assertTrue(self.value(sidebar, opened))

    def test_new_reply_shows_only_with_unseen_text_below_and_never_over_it(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        replies = [0]

        def reply():
            replies[0] += 1
            self.command(
                "conversation.reply",
                task_id=task,
                message_id=f"reply-{replies[0]}",
                text=f"Reply {replies[0]}\n\n" + "A long line of text. " * 40,
            )
            count = replies[0]
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    f"document.querySelectorAll('.message.agent').length === {count}",
                )
            )

        at_end = "nearEnd(document.getElementById('messages'))"
        pill = "!document.getElementById('new-reply').hidden"
        for _ in range(4):
            reply()
        self.wait_for(lambda: self.value(sidebar, at_end))
        # The chat moved by something other than you (the panel reflowing,
        # a notice coming and going): it keeps following, back at the end.
        self.value(sidebar, "$('messages').scrollTop = 0; true")
        self.wait_for(lambda: self.value(sidebar, at_end))
        self.assertTrue(self.value(sidebar, "followEnd"))
        reply()
        self.wait_for(lambda: self.value(sidebar, at_end))
        self.assertFalse(self.value(sidebar, pill))
        # You scroll up to read: it stays where you are, and a reply that
        # came below says so under the chat, never over its words.
        self.value(
            sidebar,
            "$('messages').dispatchEvent(new WheelEvent('wheel',"
            " {deltaY: -400, bubbles: true})); $('messages').scrollTop = 0; true",
        )
        self.wait_for(lambda: self.value(sidebar, "followEnd === false"))
        reply()
        self.wait_for(lambda: self.value(sidebar, pill))
        self.assertEqual(self.value(sidebar, "$('messages').scrollTop"), 0)
        self.assertFalse(
            self.value(
                sidebar,
                "(() => { const pill = $('new-reply').getBoundingClientRect();"
                " const log = $('messages').getBoundingClientRect();"
                " return pill.top < log.bottom - 1; })()",
            )
        )
        # Read down to the end yourself: nothing unseen is left, so it goes.
        self.value(
            sidebar,
            "$('messages').dispatchEvent(new WheelEvent('wheel',"
            " {deltaY: 4000, bubbles: true}));"
            " $('messages').scrollTop = $('messages').scrollHeight; true",
        )
        self.wait_for(lambda: not self.value(sidebar, pill))
        self.assertTrue(self.value(sidebar, "followEnd"))

    def test_a_link_in_a_reply_opens_in_a_new_tab_beside_yours(self):
        window, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="cited",
            text="[Penguin lists it at £19.99](http://127.0.0.1:9/penguin), and"
            " Bookshop at http://127.0.0.1:9/bookshop. Not [this](steed://settings).",
        )
        self.wait_for(
            lambda: (
                self.value(sidebar, "document.querySelectorAll('a.link').length") == 2
            )
        )
        # Each shows where it goes when pointed at.
        self.assertEqual(
            self.value(
                sidebar,
                "[...document.querySelectorAll('.message.agent .link')]"
                ".map(l => [l.textContent, l.title, l.tagName])",
            ),
            [
                ["Penguin lists it at £19.99", "http://127.0.0.1:9/penguin", "A"],
                ["http://127.0.0.1:9/bookshop", "http://127.0.0.1:9/bookshop", "A"],
                ["this", "steed://settings", "SPAN"],
            ],
        )
        before = len(window.tabs)
        first = window.tabs[window.current_tab_index]
        self.value(sidebar, "document.querySelector('a.link').click(); true")
        self.wait_for(lambda: len(window.tabs) == before + 1)
        opened = window.tabs[window.current_tab_index]
        self.assertIs(window.tabs[window.tabs.index(first) + 1], opened)
        self.wait_for(lambda: opened.url().toString() == "http://127.0.0.1:9/penguin")
        # Only web addresses: anything else the page might ask for is ignored.
        for address in (
            "javascript:alert(1)",
            "steed://settings",
            "file:///etc/passwd",
        ):
            sidebar._on_command(
                {"action": "open_link", "context": sidebar._context, "value": address}
            )
        self.value(sidebar, "document.querySelector('span.link').click(); true")
        self.app.processEvents()
        self.assertEqual(len(window.tabs), before + 1)

    def test_attach_this_page_follows_the_tab_you_are_on_at_once(self):
        window, sidebar = self.loaded()
        first = window.tabs[window.current_tab_index]
        first.setHtml(
            "<title>httpbin form</title><form></form>",
            QUrl("https://forms.example/post"),
        )
        self.wait_for(lambda: first.title() == "httpbin form")
        self.connect_task(sidebar)
        self.wait_for(lambda: self.value(sidebar, "state.active"))
        sidebar._publish()
        offered = "!$('page-offer').hidden && $('offer-title').textContent"
        self.wait_for(lambda: self.value(sidebar, offered) == "httpbin form")
        # Another tab: the offer is that tab's at once, without touching the
        # message box first.
        second = window._new_tab(url="about:blank", return_tab=True)
        second.setHtml(
            "<title>Horse</title><p>Horses.</p>", QUrl("https://wiki.example/Horse")
        )
        self.wait_for(lambda: self.value(sidebar, offered) == "Horse")
        window._switch_tab(window.tabs.index(first))
        self.wait_for(lambda: self.value(sidebar, offered) == "httpbin form")
        # The tab you are on moving to another page: the offer follows it.
        first.setHtml(
            "<title>Ducks</title><p>Ducks.</p>", QUrl("https://search.example/?q=ducks")
        )
        self.wait_for(lambda: self.value(sidebar, offered) == "Ducks")

    def test_the_model_list_stays_inside_the_start_panel(self):
        # Its choices say what each model is for ("Fable · most capable,
        # slowest, uses the most"), and the list ran past the sidebar's edge.
        window, sidebar = self.loaded()
        with patch.object(
            sidebar,
            "_agent_choices",
            return_value=[("codex", "Codex"), ("claude", "Claude Code")],
        ):
            sidebar.set_agent("claude")
            sidebar._publish()
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    "!$('welcome').hidden && [...$('welcome-model').options]"
                    ".some(o => o.title.startsWith('Fable · '))",
                )
            )
            fits = self.value(
                sidebar,
                """(() => { const pick = $('welcome-model'), panel = $('welcome');
                  pick.value = [...pick.options].find(o => o.textContent.startsWith('Fable')).value;
                  const box = pick.getBoundingClientRect(), room = panel.getBoundingClientRect();
                  const inside = room.right - parseFloat(getComputedStyle(panel).paddingRight);
                  return [box.right <= inside + 0.5, box.right <= document.documentElement.clientWidth,
                    getComputedStyle(pick).textOverflow]; })()""",
            )
        # Cut short in the closed box if ever too long for it.
        self.assertEqual(fits, [True, True, "ellipsis"])

    def test_the_start_panels_model_reads_whole_at_the_sidebars_width(self):
        # Walk r10a: the start-a-chat model menu read "GPT-6.1 Terra
        # (default) · Efficient mod…". The closed box has the model's name;
        # what each is for shows in the open list, and on hover.
        from browser.agents.providers import agent_models

        window, sidebar = self.loaded()
        agent_models.remember_list(
            window.config,
            "codex",
            [
                (
                    "gpt-6.1-terra",
                    "GPT-6.1 Terra",
                    "Efficient model for everyday tasks and quick questions.",
                ),
                ("gpt-6.2-sol", "GPT-6.2-Sol", "Frontier model for complex work."),
            ],
            "gpt-6.1-terra",
        )
        with patch.object(
            sidebar,
            "_agent_choices",
            return_value=[("codex", "Codex"), ("claude", "Claude Code")],
        ):
            sidebar.set_agent("codex")
            sidebar._publish()
            self.wait_for(
                lambda: self.value(
                    sidebar,
                    "!$('welcome').hidden && !$('welcome-model-row').hidden"
                    " && $('welcome-model').options.length > 2",
                )
            )
            control = "window.steedControls.controlOf($('welcome-model'))"
            self.wait_for(
                lambda: (
                    self.value(sidebar, f"{control}.textContent")
                    == "GPT-6.1 Terra (default)"
                )
            )
            fits = self.value(
                sidebar,
                f"(b => {{ const t = b.querySelector('.steed-select-text');"
                f" return t.scrollWidth <= t.clientWidth + 1; }})({control})",
            )
            self.value(sidebar, f"{control}.click(); true")
            rows = (
                "[...document.querySelectorAll('.steed-list [role=option]')].map(r =>"
                " [r.querySelector('.steed-list-title').textContent,"
                " r.querySelector('.steed-list-detail')?.textContent || ''])"
            )
            self.wait_for(lambda: len(self.value(sidebar, rows)) == 3)
            seen = [
                self.value(sidebar, f"{control}.textContent"),
                fits,
                self.value(sidebar, rows),
                self.value(sidebar, "$('welcome-model').title"),
            ]
        self.assertEqual(
            seen,
            [
                "GPT-6.1 Terra (default)",
                True,
                [
                    # In plain words (round 12), from what Codex says of each,
                    # under each name in the open list.
                    ["GPT-6.1 Terra (default)", "quick and light"],
                    ["GPT-6.2 Sol", "the largest: careful and slower, uses the most"],
                    ["Other model…", ""],
                ],
                "Model: GPT-6.1 Terra (default) · quick and light",
            ],
        )
        # Opened, the box keeps its place: the list lies over the page, so
        # the hints never push Model onto a line of its own.
        line = (
            f"Math.abs({control}.getBoundingClientRect().top"
            " - $('welcome-model-row').querySelector('label')"
            ".getBoundingClientRect().top) < 20"
        )
        self.assertTrue(self.value(sidebar, line))

    def test_models_say_what_they_are_for(self):
        from browser.agents.providers import agent_models

        window, sidebar = self.loaded()
        # Each choice with what it is for (shown in the open list, and on
        # hover; the closed box has the name).
        texts = "id => [...$(id).options].map(o => o.title)"
        with patch.object(
            sidebar,
            "_agent_choices",
            return_value=[("codex", "Codex"), ("claude", "Claude Code")],
        ):
            # Claude Code's own aliases: what Steed knows of each.
            sidebar.set_agent("claude")
            sidebar._publish()
            self.wait_for(
                lambda: (
                    self.value(sidebar, f"({texts})('welcome-model')")
                    == [
                        "Claude Code's default",
                        # Plain words, the same for every agent (round 12,
                        # ai: the names said nothing of fast, cheap, careful).
                        "Fable · the largest: careful and slower, uses the most",
                        "Opus · careful and slower, uses more",
                        "Sonnet · fast, for everyday questions",
                        "Haiku · fast and light, uses the least",
                        "Other model…",  # Your own, as before.
                    ]
                )
            )
            # The one chosen says what it is for under it, without opening
            # the list.
            hint = "document.getElementById('welcome-model-hint')"
            self.assertTrue(self.value(sidebar, hint + ".hidden"))  # Not known.
            sidebar.set_model("haiku")
            self.wait_for(
                lambda: (
                    self.value(sidebar, hint + ".textContent")
                    == "Fast and light, uses the least."
                )
            )
            self.assertFalse(self.value(sidebar, hint + ".hidden"))
            # Codex's: what Codex says of each.
            agent_models.remember_list(
                window.config,
                "codex",
                [
                    (
                        "gpt-6-luna",
                        "GPT-6-Luna",
                        "Fast and affordable model for easier tasks.",
                    ),
                    (
                        "gpt-6-astra",
                        "GPT-6-Astra",
                        "Frontier intelligence for the most demanding work.",
                    ),
                ],
                "gpt-6-luna",
            )
            sidebar.set_agent("codex")
            sidebar._publish()
            # In the same plain words, from what Codex says of each.
            self.wait_for(
                lambda: (
                    "GPT-6 Astra · the largest: careful and slower, uses the most"
                    in self.value(sidebar, f"({texts})('welcome-model')")
                )
            )
            # The default once, with what it is for.
            self.assertIn(
                "GPT-6 Luna (default) · fast and light, uses the least",
                self.value(sidebar, f"({texts})('welcome-model')"),
            )
            self.assertEqual(
                self.value(sidebar, hint + ".textContent"),
                "Fast and light, uses the least.",
            )
        # By the message box: the name, and the hints in the open list
        # (Steed's glass list: each name over what it is for).
        names = self.value(
            sidebar,
            """(() => { const next = structuredClone(state);
              next.chat_models = [["sonnet", "Sonnet"], ["haiku", "Haiku"]];
              next.chat_model = "sonnet"; next.chat_model_ready = true;
              next.chat_model_hints = {haiku: "fastest, uses the least"};
              next.chat_agent = next.agents[0]?.id || "";
              window.steedUI.render(next);
              const pick = $('chat-model');
              return [...pick.options].map(o => o.textContent); })()""",
        )
        self.assertEqual(names, ["Sonnet", "Haiku"])
        control = "window.steedControls.controlOf($('chat-model'))"
        self.wait_for(lambda: self.value(sidebar, f"{control}.textContent") == "Sonnet")
        self.value(sidebar, f"{control}.click(); true")
        rows = (
            "[...document.querySelectorAll('.steed-list [role=option]')].map(r =>"
            " [r.querySelector('.steed-list-title').textContent,"
            " r.querySelector('.steed-list-detail')?.textContent || ''])"
        )
        self.wait_for(lambda: self.value(sidebar, rows))
        self.assertEqual(
            self.value(sidebar, rows),
            [["Sonnet", ""], ["Haiku", "fastest, uses the least"]],
        )
        self.assertEqual(self.value(sidebar, f"{control}.textContent"), "Sonnet")
