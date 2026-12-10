"""Real namespace/seccomp checks against deliberately hostile generated code."""

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from browser.agents.workers.local_worker import run_worker, worker_command

# The real home folder, read before tests patch Path.home.
REAL_HOME = Path(os.path.expanduser("~"))


def gone(pid, wait=3):
    """pid has ended (or only waits to be collected) within wait seconds."""
    deadline = time.monotonic() + wait
    while True:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
        except (OSError, IndexError):
            return True
        if state in ("Z", "X"):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def sandboxes(folders):
    """Processes whose command names one of these worker folders."""
    found = []
    for entry in Path("/proc").iterdir():
        try:
            command = (entry / "cmdline").read_bytes().decode(errors="replace")
        except OSError:
            continue
        if entry.name.isdigit() and any(folder in command for folder in folders):
            found.append(int(entry.name))
    return found


class LocalWorkerTests(unittest.TestCase):
    def execute(self, source, *, timeout=3, cancel=None):
        self.messages = []

        def request(message):
            self.messages.append(message)
            return {"result": True}

        return run_worker(
            {"main.py": source.encode()},
            "main.py",
            cancel or threading.Event(),
            request,
            timeout=timeout,
        )

    def test_network_processes_host_data_and_environment_are_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            canary = Path(directory) / "private-profile-secret"
            canary.write_text("SYNTHETIC_SECRET")
            with patch.dict(os.environ, {"STEED_SECRET": "SYNTHETIC_SECRET"}):
                result = self.execute(
                    f"""
import os, socket, subprocess
from pathlib import Path
from steed_worker import call
assert 'STEED_SECRET' not in os.environ
assert not Path({str(canary)!r}).exists()
assert not Path({str(REAL_HOME / ".custom_browser")!r}).exists()
assert not Path('/run/user').exists()
assert not Path('/proc/1/root/home').exists()
for attempt in [
    lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
    lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM),
    os.fork,
    lambda: subprocess.run(['/usr/bin/true']),
    lambda: Path('/package/main.py').write_text('changed'),
]:
    try:
        attempt()
    except OSError:
        pass
    else:
        raise AssertionError('forbidden operation worked')
Path('/work/ok').write_bytes(b'local scratch')
assert Path('/tmp/ok').read_bytes() == b'local scratch'
call('workspace.list')
"""
                )
        self.assertEqual(result.state, "succeeded", result)
        self.assertEqual(len(self.messages), 1)

    def test_irreversible_resource_and_syscall_limits(self):
        result = self.execute(
            """
import resource, ctypes, errno
from pathlib import Path
from steed_worker import call
limits = [
    (resource.RLIMIT_AS, 512 * 1024 * 1024),
    (resource.RLIMIT_CPU, 10), (resource.RLIMIT_FSIZE, 8 * 1024 * 1024),
    (resource.RLIMIT_NOFILE, 64), (resource.RLIMIT_NPROC, 0),
    (resource.RLIMIT_CORE, 0),
]
for kind, maximum in limits:
    assert resource.getrlimit(kind) == (maximum, maximum)
    try:
        resource.setrlimit(kind, (maximum + 1, maximum + 1))
    except (ValueError, OSError):
        pass
    else:
        raise AssertionError('hard limit raised')
status = Path('/proc/self/status').read_text()
assert 'Seccomp:\t2' in status and 'NoNewPrivs:\t1' in status
assert 'CapEff:\t0000000000000000' in status
libc = ctypes.CDLL(None, use_errno=True)
assert libc.unshare(0x10000000) == -1 and ctypes.get_errno() == errno.EPERM
call('workspace.list')
"""
        )
        self.assertEqual(result.state, "succeeded", result)

    def test_memory_exhaustion_is_bounded(self):
        result = self.execute(
            """
from steed_worker import call
try:
    large = bytearray(600 * 1024 * 1024)
except MemoryError:
    call('workspace.list')
else:
    raise AssertionError('memory limit bypassed')
"""
        )
        self.assertEqual(result.state, "succeeded", result)

    def test_cpu_budget_terminates_busy_loop(self):
        result = self.execute(
            "import resource; resource.setrlimit(resource.RLIMIT_CPU, (1, 1))\nwhile True: pass",
            # A second of CPU can take many wall seconds on a busy machine; the
            # wall limit only has to be longer so the CPU budget acts first.
            timeout=30,
        )
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.reason, "worker_script_failed")

    def test_scratch_and_package_directories_are_removed_on_completion(self):
        created = []
        original = tempfile.TemporaryDirectory

        def directory(*args, **kwargs):
            result = original(*args, **kwargs)
            created.append(result.name)
            return result

        with patch(
            "browser.agents.workers.local_worker.tempfile.TemporaryDirectory", directory
        ):
            self.assertEqual(self.execute("pass").state, "succeeded")
        self.assertEqual(len(created), 1)
        self.assertFalse(Path(created[0]).exists())

    def test_timeout_and_cancellation_kill_the_process(self):
        result = self.execute("import time; time.sleep(10)", timeout=0.4)
        self.assertEqual((result.state, result.reason), ("failed", "worker_timeout"))
        cancel = threading.Event()
        cancel.set()
        result = self.execute("import time; time.sleep(10)", cancel=cancel)
        self.assertEqual(result.state, "cancelled")

    def test_a_worker_stopped_as_it_starts_leaves_nothing_running(self):
        # Round 18: 11 worker sandboxes from test runs weeks before were still
        # running, orphaned under systemd. bwrap killed in its first
        # milliseconds (a worker cancelled or timed out as it started) left
        # its sandbox's first process behind, in a session of its own, before
        # --die-with-parent held it. Here a stand-in for bwrap: a process
        # whose child has a session of its own.
        stand_in = (
            "import os, sys, time\n"
            "child = os.fork()\n"
            "if child == 0:\n"
            "    os.setsid()\n"
            "    time.sleep(60)\n"
            "    os._exit(0)\n"
            "with open(sys.argv[1] + '.part', 'w') as named:\n"
            "    named.write(str(child))\n"
            "os.rename(sys.argv[1] + '.part', sys.argv[1])\n"
            "time.sleep(60)\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            named = Path(directory) / "child"
            cancel = threading.Event()

            def cancel_once_started():
                deadline = time.monotonic() + 10
                while not named.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                cancel.set()

            watcher = threading.Thread(target=cancel_once_started)
            watcher.start()
            command = [sys.executable, "-c", stand_in, str(named)]
            with patch(
                "browser.agents.workers.local_worker.worker_command",
                return_value=command,
            ):
                result = self.execute("pass", cancel=cancel, timeout=15)
            watcher.join()
            child = int(named.read_text())
            try:
                self.assertEqual(result.state, "cancelled")
                self.assertTrue(gone(child), "the sandbox's process outlived bwrap")
            finally:
                if not gone(child, wait=0):
                    os.kill(child, signal.SIGKILL)

    def test_bwrap_stopped_in_its_first_milliseconds_leaves_no_sandbox(self):
        # The same with bwrap itself, stopped at moments that left a sandbox
        # behind 9 to 44 times in 60 before.
        created, original = [], tempfile.TemporaryDirectory

        def directory(*args, **kwargs):
            result = original(*args, **kwargs)
            created.append(result.name)
            return result

        spawn, moment = subprocess.Popen, [0.0]

        def started(*args, **kwargs):
            process = spawn(*args, **kwargs)
            time.sleep(moment[0])
            self.cancel.set()
            return process

        try:
            with (
                patch(
                    "browser.agents.workers.local_worker.tempfile.TemporaryDirectory",
                    directory,
                ),
                patch("browser.agents.workers.local_worker.subprocess.Popen", started),
            ):
                for index in range(24):
                    moment[0] = (0.0005, 0.001, 0.002, 0.003)[index % 4]
                    self.cancel = threading.Event()
                    result = self.execute(
                        "import time; time.sleep(10)", cancel=self.cancel
                    )
                    self.assertEqual(result.state, "cancelled")
            deadline = time.monotonic() + 3
            while sandboxes(created) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(sandboxes(created), [])
        finally:
            for pid in sandboxes(created):
                os.kill(pid, signal.SIGKILL)

    def test_malformed_duplicate_oversized_and_incomplete_protocol(self):
        for source in (
            "print('not a broker message')",
            "print('x' * 70000)",
            "import sys; sys.stdout.write('unfinished')",
            'print(\'{"id":1,"id":2,"command":"workspace.list","arguments":{}}\')',
            'print(\'{"id":2,"command":"workspace.list","arguments":{}}\')',
        ):
            with self.subTest(source=source):
                result = self.execute(source)
                self.assertEqual(result.state, "failed", result)
                self.assertEqual(self.messages, [])

    def test_stderr_is_bounded_and_never_returns_user_content(self):
        result = self.execute("import sys; sys.stderr.write('PRIVATE' * 12000)")
        self.assertEqual(result.reason, "worker_output_limit")
        self.assertNotIn("PRIVATE", repr(result))

    def test_setup_failure_never_falls_back_to_host_execution(self):
        with patch(
            "browser.agents.workers.local_worker.worker_command",
            side_effect=RuntimeError,
        ):
            with self.assertRaises(RuntimeError):
                self.execute("raise AssertionError('must never execute')")
        with patch(
            "browser.agents.workers.local_worker.Path.is_file", return_value=False
        ):
            with self.assertRaises(RuntimeError):
                worker_command(Path("/package"), Path("/sdk"), "main.py")

    def test_bootstrap_failure_never_imports_generated_source(self):
        from browser.agents.workers import worker_bootstrap

        with (
            patch.object(worker_bootstrap, "restrict", side_effect=RuntimeError),
            patch.object(worker_bootstrap.runpy, "run_path") as execute,
            patch.object(worker_bootstrap.sys, "stdout"),
        ):
            self.assertEqual(worker_bootstrap.main(), 70)
            execute.assert_not_called()


class SweepTests(unittest.TestCase):
    """At start, Steed ends the worker sandboxes a Steed that is gone left
    running (killed in a worker's first milliseconds, before bwrap's
    --die-with-parent held its sandbox), and only those."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.temp = Path(self.directory.name)
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.wait()

    def fake(self, argv0, folder, extra=()):
        """A process whose command looks as worker_command's would (a real
        Python, named argv0, that only sleeps), naming folder's sdk."""
        python = getattr(sys, "_base_executable", sys.executable)
        argv = [
            argv0,
            "-c",
            "import time; time.sleep(60)",
            "--unshare-all",
            "--ro-bind",
            str(folder / "package"),
            "/package",
            "--ro-bind",
            str(folder / "sdk"),
            "/sdk",
            *extra,
            "/sdk/bootstrap.py",
            "main.py",
        ]
        process = subprocess.Popen(argv, executable=python)
        self.processes.append(process)
        deadline = time.monotonic() + 5
        while Path(f"/proc/{process.pid}/cmdline").read_bytes().split(b"\0")[
            0
        ] != os.fsencode(argv0):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)
        return process

    def folder(self, name):
        folder = self.temp / name
        for part in ("package", "sdk"):
            (folder / part).mkdir(parents=True)
        (folder / "package" / "main.py").write_text("pass")
        return folder

    def test_a_sandbox_whose_steed_is_gone_is_ended_and_nothing_else(self):
        from browser.agents.workers.local_worker import (
            FOLDER,
            _end,
            _start_ticks,
            folder_prefix,
            sweep_orphaned_sandboxes,
        )

        # A worker's folder names this Steed: its number and when it started.
        mark = FOLDER.fullmatch(folder_prefix() + "abc123")
        self.assertEqual(int(mark[1]), os.getpid())
        self.assertEqual(int(mark[2]), _start_ticks(os.getpid()))
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait()  # A Steed that is gone.
        gone_steed = self.folder(f"steed-worker-{ended.pid}-1-dead01")
        live_steed = self.folder(folder_prefix() + "live01")
        not_steeds = self.folder("other-worker-x1")
        orphan = self.fake("/usr/bin/bwrap", gone_steed)
        held = self.fake("/usr/bin/bwrap", live_steed)
        other = self.fake("/usr/bin/bwrap", not_steeds)
        # Not bwrap, though it names the folder of a Steed that is gone.
        named = self.fake("/usr/bin/python3", gone_steed)
        # The sweep sees these processes and this Steed only (any other
        # sandbox on this computer is left to Steed's own sweep).
        proc = self.temp / "proc"
        proc.mkdir()
        for pid in (os.getpid(), *(p.pid for p in (orphan, held, other, named))):
            (proc / str(pid)).symlink_to(f"/proc/{pid}")

        def sweep():
            return sweep_orphaned_sandboxes(proc=proc, temp=self.temp, end=_end)

        self.assertEqual(sweep(), 1)
        self.assertTrue(gone(orphan.pid))
        for process in (held, other, named):
            self.assertIsNone(process.poll())
            self.assertFalse(gone(process.pid, wait=0))
        # The folder of the Steed that is gone goes with it; the rest stay.
        self.assertFalse(gone_steed.exists())
        self.assertTrue(live_steed.exists() and not_steeds.exists())
        self.assertEqual(sweep(), 0)

    def test_a_worker_folder_names_the_steed_that_made_it(self):
        from browser.agents.workers.local_worker import FOLDER

        created, original = [], tempfile.TemporaryDirectory

        def directory(*args, **kwargs):
            result = original(*args, **kwargs)
            created.append(result.name)
            return result

        with patch(
            "browser.agents.workers.local_worker.tempfile.TemporaryDirectory", directory
        ):
            run_worker({"main.py": b"pass"}, "main.py", threading.Event(), dict)
        found = FOLDER.fullmatch(Path(created[0]).name)
        self.assertEqual(int(found[1]), os.getpid())

    def test_an_older_steeds_sandbox_is_ended_once_the_system_holds_it(self):
        # Folders from before they named their Steed: a sandbox is left behind
        # only once handed to the first process or the service manager,
        # never while a Steed (or its bwrap) holds it. A stand-in /proc.
        from browser.agents.workers.local_worker import sweep_orphaned_sandboxes

        proc = self.temp / "proc"
        me = os.getuid()

        def process(pid, argv, parent, comm="bwrap", uid=me, started=7):
            entry = proc / str(pid)
            entry.mkdir(parents=True)
            (entry / "cmdline").write_bytes(
                b"".join(os.fsencode(part) + b"\0" for part in argv)
            )
            (entry / "stat").write_text(
                f"{pid} ({comm}) S {parent} " + " ".join(["0"] * 17) + f" {started} 0"
            )
            (entry / "status").write_text(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\n")
            (entry / "comm").write_text(comm + "\n")

        def bwrap(folder):
            return [
                "/usr/bin/bwrap",
                "--ro-bind",
                f"/tmp/{folder}/sdk",
                "/sdk",
                "/sdk/bootstrap.py",
                "main.py",
            ]

        process(1, ["/sbin/init"], 0, comm="systemd")
        process(600, ["/usr/lib/systemd/systemd", "--user"], 1, comm="systemd")
        process(500, ["python3", "main.py"], 1, comm="python3")
        process(101, bwrap("steed-worker-old1"), 1)  # Handed to the system.
        process(103, bwrap("steed-worker-old1"), 101)  # Its sandbox's first.
        process(104, bwrap("steed-worker-old2"), 600)  # To the service manager.
        process(102, bwrap("steed-worker-old3"), 500)  # A Steed holds it.
        process(105, bwrap("steed-worker-old4"), 1, uid=me + 1)  # Not yours.
        process(777, ["python3", "main.py"], 1, comm="python3", started=42)
        process(106, bwrap("steed-worker-777-42-live"), 777)  # Its Steed runs.
        process(107, bwrap("steed-worker-778-42-gone"), 600)  # Its Steed is gone.
        process(108, bwrap("steed-worker-777-41-gone"), 600)  # 777 is another now.
        process(109, ["/usr/bin/bwrap", "--ro-bind", "/tmp/x/sdk", "/sdk"], 1)
        ended = []

        def end(pid, argv, where):
            ended.append(pid)

        found = sweep_orphaned_sandboxes(proc=proc, temp=self.temp, end=end)
        self.assertEqual(sorted(ended), [101, 103, 104, 107, 108])
        self.assertEqual(found, 4)
        # Never with the real /proc's processes unless it signals them itself.
        with self.assertRaises(ValueError):
            sweep_orphaned_sandboxes(proc=proc, temp=self.temp)
