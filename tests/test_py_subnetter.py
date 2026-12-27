"""Offline contract tests. Never use the desktop clipboard."""

import contextlib
import io
import ipaddress
import os
from pathlib import Path
import random
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import py_subnetter as app

SAMPLE = app.plan_split(ipaddress.ip_network("192.0.2.0/24"), 26)
EXPECTED = b"192.0.2.0/26\n192.0.2.64/26\n192.0.2.128/26\n192.0.2.192/26\n"
COMMAND = [sys.executable, "-IB", "-X", "dev", "-X", "warn_default_encoding",
           "-W", "error", str(ROOT / "py_subnetter.py")]


class Arithmetic(unittest.TestCase):
    def test_every_length(self):
        for cls, width in [(ipaddress.IPv4Network, 32), (ipaddress.IPv6Network, 128)]:
            for p in range(width + 1):
                parent = cls((0, p))
                for c in range(p + 1, width + 1):
                    plan = app.plan_split(parent, c)
                    step = 2 ** (width - c)
                    self.assertEqual(plan.count * step, 2 ** (width - p))
                    self.assertEqual(cls(plan.first), cls((0, c)))
                    self.assertEqual(int(cls(plan.last).network_address) + step, 2 ** (width - p))
                for invalid in (-1, p - 1, p, width + 1):
                    with self.assertRaises(ValueError):
                        app.plan_split(parent, invalid)

    def test_coverage(self):
        rng = random.Random(20261226)
        cases = [("192.168.0.0/16", 24), ("192.0.2.0/31", 32),
                 ("0.0.0.0/0", 1), ("2001:db8::/32", 48),
                 ("2001:db8::/48", 56), ("2001:db8::/48", 64),
                 ("2001:db8::/127", 128), ("::/0", 1), ("::/127", 128)]
        for cls, width in [(ipaddress.IPv4Address, 32), (ipaddress.IPv6Address, 128)]:
            for _ in range(100):
                p = rng.randrange(width)
                start = rng.getrandbits(p) << (width - p)
                cases.append((f"{cls(start)}/{p}", min(width, p + rng.randint(1, 8))))
        for raw, c in cases:
            parent, changed = app.parse_parent(raw)
            self.assertFalse(changed)
            plan = app.plan_split(parent, c)
            cursor = int(parent.network_address)
            step = 2 ** (parent.max_prefixlen - c)
            for block in app.chunks(plan):
                self.assertTrue(block.endswith(b"\n"))
                for line in block.decode("ascii").splitlines():
                    self.assertEqual(line, f"{type(parent.network_address)(cursor)}/{c}")
                    cursor += step
            self.assertEqual(cursor, int(parent.broadcast_address) + 1)
        self.assertEqual(b"".join(app.chunks(SAMPLE)), EXPECTED)

    def test_mapped_spelling(self):
        net, _ = app.parse_parent("::ffff:192.0.2.0/127")
        self.assertEqual(b"".join(app.chunks(app.plan_split(net, 128))),
                         b"::ffff:192.0.2.0/128\n::ffff:192.0.2.1/128\n")

    def test_parsing(self):
        for raw, expected in [("192.0.2.37/24", "192.0.2.0/24"),
                              ("2001:DB8::1/48", "2001:db8::/48")]:
            net, changed = app.parse_parent(raw)
            self.assertTrue(changed)
            self.assertEqual(str(net), expected)
            self.assertEqual(app.parse_parent(expected), (net, False))
        for raw in ["", "1.2.3.4", "1.2.3.4/255.255.0.0", "fe80::%en0/64",
                    "192.0.2.0/32", "::/128", ":::/4", "::/129", "1.2.3.04/24",
                    "::/00", "::/+1", "::/١", "::/1_2", "::/-1", ":://3"]:
            with self.assertRaises(ValueError, msg=raw):
                app.parse_parent(raw)

    def test_refuse_before_generation(self):
        plan = app.plan_split(ipaddress.IPv6Network("::/0"), 128)
        self.assertEqual(plan.count, 2 ** 128)
        with patch.object(app, "chunks") as generate, contextlib.redirect_stdout(io.StringIO()):
            app.deliver(plan)
            generate.assert_not_called()

    def test_limits(self):
        self.assertEqual((app.SCREEN_LIMIT, app.CLIP_LIMIT, app.CONFIRM_SIZE, app.FILE_LIMIT),
                         (2**20, 2**26, 2**30, 2**34))
        for p, expected in [(48, 2883584), (40, 704 << 20), (38, 2816 << 20), (32, 176 << 30)]:
            plan = app.plan_split(ipaddress.IPv6Network(f"2001:db8::/{p}"), 64)
            self.assertEqual(plan.maximum, expected)
        with patch.object(app, "confirm", side_effect=[True, False]) as confirm, \
                patch.object(app, "chunks") as generate, contextlib.redirect_stdout(io.StringIO()):
            app.deliver(app.plan_split(ipaddress.IPv6Network("::/38"), 64))
            self.assertIn("Continue with file export?", confirm.call_args.args[0])
            generate.assert_not_called()


class Files(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test रेंज.txt"

    def test_create_and_replace(self):
        self.assertTrue(app.export(SAMPLE, self.path))
        self.assertEqual(self.path.read_bytes(), EXPECTED)
        self.path.write_bytes(b"old")
        with patch.object(app, "confirm", return_value=False):
            self.assertFalse(app.export(SAMPLE, self.path))
        self.assertEqual(self.path.read_bytes(), b"old")
        with patch.object(app, "confirm", return_value=True):
            self.assertTrue(app.export(SAMPLE, self.path))
        self.assertEqual(self.path.read_bytes(), EXPECTED)

    def test_failure_and_cleanup(self):
        self.path.write_bytes(b"old")
        for owner, name, error in [(app.os, "fsync", OSError(28, "disk full")),
                                   (app.os, "replace", PermissionError()),
                                   (app, "write_chunks", KeyboardInterrupt()),
                                   (app, "write_chunks", SystemExit(143))]:
            with patch.object(owner, name, side_effect=error), \
                    patch.object(app, "confirm", return_value=True), self.assertRaises(type(error)):
                app.export(SAMPLE, self.path)
            self.assertEqual(self.path.read_bytes(), b"old")
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_racing_writer(self):
        def concurrent_write(*args):
            self.path.write_bytes(b"other writer")
        for exists in (False, True):
            if exists:
                self.path.write_bytes(b"initial")
            with patch.object(app, "write_chunks", side_effect=concurrent_write), \
                    patch.object(app, "confirm", return_value=True), self.assertRaises(OSError):
                app.export(SAMPLE, self.path)
            self.assertEqual(self.path.read_bytes(), b"other writer")

    def test_unsuitable(self):
        with self.assertRaises(OSError):
            app.export(SAMPLE, self.path.parent)
        with patch.object(app.shutil, "disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaises(OSError):
                app.export(SAMPLE, self.path)
        if os.name == "posix":
            self.path.symlink_to("missing")
            with self.assertRaises(OSError):
                app.export(SAMPLE, self.path)


class QuitCommands(unittest.TestCase):
    def session(self, data: str, *, copied: bool = False) -> str:
        output = io.StringIO()
        with patch.object(sys, "argv", ["app"]), patch.object(signal, "signal"), \
                patch.object(sys, "stdin", io.StringIO(data)), patch.object(app, "copy", return_value=copied), \
                contextlib.redirect_stdout(output):
            self.assertEqual(app.main(), 0)
            self.assertEqual(sys.stdin.read(), "unread\n")
        text = output.getvalue()
        self.assertEqual(text.count("Exiting."), 1)
        self.assertNotIn("Interrupted", text)
        return text

    def test_quit_after_repeat(self):
        text = self.session("100.64.0.0/10\n12\n\ny\nq\nunread\n", copied=True)
        self.assertIn("Last subnet:        100.112.0.0/12", text)
        self.assertEqual(text.count("Enter the prefix to subnet"), 2)
        self.assertNotIn("Error:", text)

    def test_quit_at_every_prompt(self):
        split = "192.0.2.0/24\n26\n"
        prompts = [
            ("", "Enter the prefix"),
            ("192.0.2.1/24\n", "Host bits"),
            ("192.0.2.0/24\n", "New prefix length"),
            (split, "Display in terminal?"),
            (split + "n\n", "Export to a file?"),
            ("::/38\n64\ny\n", "Continue with file export?"),
            (split + "n\ny\n", "Destination file"),
            (split + "n\ny\noriginal\n", "Overwrite 'original'?"),
            (split + "n\nn\n", "Subnet again?"),
        ]
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            original = Path("original")
            original.write_bytes(b"keep")
            for answers, prompt in prompts:
                for command in ("q", "quit", "exit", "Q", "QuIt", "EXIT"):
                    with self.subTest(prompt=prompt, command=command), patch.object(app, "chunks") as generate:
                        text = self.session(answers + command + "\nunread\n")
                        self.assertIn(prompt, text.splitlines()[-2])
                        generate.assert_not_called()
                        self.assertEqual(original.read_bytes(), b"keep")
                        self.assertEqual(list(Path.cwd().iterdir()), [original.absolute()])

    def test_explicit_filenames(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            for name in ("./q", "./quit", "./exit", "quit.txt", "n", "no"):
                text = self.session(f"192.0.2.0/24\n26\nn\ny\n{name}\nexit\nunread\n")
                self.assertIn("Wrote 4 subnets", text)
                self.assertEqual(Path(name).read_bytes(), EXPECTED)
            if os.name == "posix":
                self.session("192.0.2.0/24\n26\nn\ny\n quit \nexit\nunread\n")
                self.assertEqual(Path(" quit ").read_bytes(), EXPECTED)
            with patch.object(sys, "stdin", io.StringIO(" quit \n")), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(app.ask("", preserve_spaces=True), " quit ")

    def test_quit_real_entrypoint(self):
        for data in (b" Q \n", b"192.0.2.0/24\nquit\n", b"::1/64\nEXIT\n"):
            run = subprocess.run(COMMAND, input=data, capture_output=True, timeout=5, check=True)
            self.assertEqual(run.stderr, b"")
            self.assertIn(b"Q/Quit/Exit", run.stdout)
            self.assertNotIn(b"Error:", run.stdout)
            self.assertTrue(run.stdout.endswith(b"Exiting." + os.linesep.encode("ascii")))


class RestartCommands(unittest.TestCase):
    def test_all_prompts(self):
        split = "192.0.2.0/24\n26\n"
        stages = [
            ("", "Enter the prefix"),
            ("192.0.2.1/24\n", "Host bits"),
            ("192.0.2.0/24\n", "New prefix length"),
            (split, "Display in terminal?"),
            (split + "n\n", "Export to a file?"),
            ("::/38\n64\ny\n", "Continue with file export?"),
            (split + "n\ny\n", "Destination file"),
            (split + "n\ny\noriginal\n", "Overwrite 'original'?"),
            (split + "n\nn\n", "Subnet again?"),
        ]
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            original = Path("original")
            original.write_bytes(b"keep")
            for before, prompt in stages:
                for command in ("r", "R", "restart", "ReStArT"):
                    with self.subTest(prompt=prompt, command=command):
                        data = before + command + "\n2001:db8::/126\n127\ny\nq\n"
                        output = io.StringIO()
                        with patch.object(sys, "stdin", io.StringIO(data)), patch.object(signal, "signal"), \
                                patch.object(app, "copy", return_value=False) as copy, \
                                contextlib.redirect_stdout(output):
                            self.assertEqual(app.main(), 0)
                        text = output.getvalue()
                        self.assertNotIn("Error:", text)
                        self.assertEqual(text.count("Restarting."), 1)
                        old, new = text.split("Restarting.\n")
                        self.assertIn(prompt, old.splitlines()[-1])
                        self.assertTrue(new.startswith("Enter the prefix to subnet: "))
                        self.assertIn("2001:db8::/127\n2001:db8::2/127\n", new)
                        self.assertEqual(copy.call_count, 1 + int(before.count("\n") >= 2))
                        self.assertEqual(original.read_bytes(), b"keep")
                        self.assertEqual(list(Path.cwd().iterdir()), [original.absolute()])

    def test_many_restarts(self):
        data = b"100.64.0.0/10\n r \n" * 1500 + b"q\n"
        result = subprocess.run(COMMAND, input=data, capture_output=True, timeout=10, check=True)
        self.assertEqual(result.stdout.count(b"Restarting."), 1500)
        self.assertEqual(result.stdout.count(b"Py Subnetter v"), 1)
        self.assertEqual(result.stderr, b"")

    def test_completed_file_and_literal_names(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            for name in ("./r", "./restart", "restart.txt"):
                data = f"192.0.2.0/24\n26\nn\ny\n{name}\nr\nq\n"
                with patch.object(sys, "stdin", io.StringIO(data)), patch.object(signal, "signal"), \
                        patch.object(app, "copy", return_value=False) as copy, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(app.main(), 0)
                copy.assert_called_once()
                self.assertEqual(Path(name).read_bytes(), EXPECTED)


class Startup(unittest.TestCase):
    def test_plain_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "split réseau.py"
            script.write_bytes(Path(COMMAND[-1]).read_bytes())
            (script.parent / "ipaddress.py").write_text("raise RuntimeError('shadow')\n", encoding="ascii")
            env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
            env["PYTHONPATH"] = directory
            flags = ["-B", "-X", "dev", "-X", "warn_default_encoding", "-W", "error", "--"]
            for options in ([], flags, ["-I"], ["-BW", "error"], ["-BX", "dev"]):
                run = subprocess.run([sys.executable, *options, str(script)], env=env,
                                     input=b"::/48\nrestart\nq\n", capture_output=True, timeout=10, check=True)
                self.assertEqual(run.stderr, b"")
                self.assertEqual(run.stdout.count(b"Py Subnetter v"), 1)
                self.assertEqual(run.stdout.count(b"Restarting."), 1)
                self.assertTrue(run.stdout.rstrip().endswith(b"Exiting."))

    def test_effective_flags(self):
        # Use a disposable copy to report flags immediately after the real handoff.
        source = Path(COMMAND[-1]).read_text(encoding="utf-8")
        probe = """    _isolate()
    print(sys.flags.isolated, sys.flags.dev_mode, sys.flags.warn_default_encoding,
          sys.flags.dont_write_bytecode, sys.warnoptions[-2:])
    sys.exit(0)"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flag probe.py"
            path.write_text(source.replace("    _isolate()\n", probe + "\n", 1), encoding="utf-8")
            run = subprocess.run([sys.executable, "-B", "-X", "dev", "-X", "warn_default_encoding",
                                  "-W", "default", "-W", "error", "--", str(path)],
                                 input=b"", capture_output=True, timeout=10, check=True)
            self.assertEqual(run.stdout.strip(), b"1 True 1 1 ['default', 'error']")
            self.assertEqual(run.stderr, b"")

    def test_wrapper_excluded(self):
        with patch.object(app, "__spec__", None), patch.object(sys, "argv", ["tool.py"]):
            for prefix in (["wrapper.py"], ["-c", "run()"], ["-Bm", "module"], ["-"]):
                self.assertFalse(app._direct_file(["python", *prefix, "tool.py"]))
            for prefix in ([], ["-BWerror"], ["-X", "dev", "--"], ["-Werror", "-Xdev"]):
                self.assertTrue(app._direct_file(["python", *prefix, "tool.py"]))

    def test_stdin_is_never_replayed(self):
        for args in (["-"], ["--", "-"]):
            run = subprocess.run([sys.executable, "-B", *args], input=Path(COMMAND[-1]).read_bytes(),
                                 capture_output=True, timeout=5, check=True)
            self.assertEqual(run.stderr.count(b"Warning:"), 1)
            self.assertEqual(run.stdout.count(b"Py Subnetter v"), 1)
            self.assertTrue(run.stdout.rstrip().endswith(b"Exiting."))

    def test_attempt_marker(self):
        run = subprocess.run([sys.executable, "-B", "-X", "py_subnetter_reexec", COMMAND[-1]],
                             input=b"q\n", capture_output=True, timeout=5, check=True)
        self.assertEqual(run.stderr.count(b"Warning:"), 1)
        self.assertIn(b"-I", run.stderr)
        self.assertIn(b"Exiting.", run.stdout)

    def test_import_quiet(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import py_subnetter"
        run = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT)], input=b"",
                             capture_output=True, timeout=5, check=True)
        self.assertEqual((run.stdout, run.stderr), (b"", b""))

    def test_windows_import_path(self):
        from types import SimpleNamespace

        fake = SimpleNamespace(flags=SimpleNamespace(inspect=False, interactive=False),
                               path=["script", "from_env", "stdlib"], _stdlib_dir="stdlib",
                               base_exec_prefix="base")
        with patch.object(app, "sys", fake), patch("builtins.__import__", side_effect=ImportError) as load:
            def check_path(*args):
                self.assertEqual(fake.path, ["stdlib", "base\\DLLs"])
                raise ImportError
            load.side_effect = check_path
            with self.assertRaises(ImportError):
                app._windows_start(["python"])
        self.assertEqual(fake.path, ["script", "from_env", "stdlib"])

    def test_windows_handoff(self):
        from types import SimpleNamespace

        executable = r"C:\Program Files\Python\python.exe"
        script = r"C:\My Documents\réseau.py"
        options = ["-B", "-W", "default", "-W", "error", "-X", "dev", "--", script]
        fake = SimpleNamespace(flags=SimpleNamespace(isolated=False, inspect=False, interactive=False),
                               orig_argv=[executable, *options], argv=[script], executable=executable,
                               platform="win32", _xoptions={}, stderr=io.StringIO(), path=["local", "stdlib"],
                               _stdlib_dir="stdlib", base_exec_prefix="base")
        with patch.object(app, "__spec__", None), patch.object(app, "sys", fake), \
                patch.object(subprocess, "Popen") as start:
            start.return_value.wait.side_effect = [KeyboardInterrupt(), 130]
            with self.assertRaises(SystemExit) as stopped:
                app._isolate()
            self.assertEqual(stopped.exception.code, 130)
            start.assert_called_once_with([executable, "-I", "-X", "py_subnetter_reexec", *options])
            self.assertEqual(fake.path, ["local", "stdlib"])
            start.reset_mock()
            start.side_effect = OSError("unavailable")
            app._isolate()
            self.assertEqual(fake.stderr.getvalue().count("Warning:"), 1)
            start.assert_called_once()
            start.reset_mock()
            fake.flags.inspect = True
            app._isolate()
            start.assert_not_called()
            self.assertIn("interactive inspection", fake.stderr.getvalue())
            fake.flags.inspect = False
            fake.flags.isolated = True
            app._isolate()
            start.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "POSIX exec failure")
    def test_exec_failure(self):
        code = (
            "import sys, posix, runpy\n"
            "def fail(*args): raise OSError('failed exec')\n"
            "posix.execv = fail\n"
            "sys.orig_argv = [sys.executable, sys.argv[1]]\n"
            "sys.argv = sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        run = subprocess.run([sys.executable, "-B", "-c", code, COMMAND[-1]], input=b"q\n",
                             capture_output=True, timeout=5, check=True)
        self.assertIn(b"failed exec", run.stderr)
        self.assertEqual(run.stderr.count(b"Warning:"), 1)
        self.assertTrue(run.stdout.endswith(b"Exiting.\n"))


class Session(unittest.TestCase):
    def test_prompt_loop(self):
        data = ("a" * 5000 + "\n\x1b\nbad\n192.0.2.1/24\nn\n2001:DB8::1/126\ny\n"
                "127.0\n126\n/127\ny\ny\n 192.0.2.0/24 \n26\nn\nn\nn\n")
        output = io.StringIO()
        with patch.object(app, "helpers", return_value=[]), patch.object(sys, "argv", ["app"]), \
                patch.object(sys, "stdin", io.StringIO(data)), patch.object(signal, "signal"), \
                contextlib.redirect_stdout(output):
            self.assertEqual(app.main(), 0)
        text = output.getvalue()
        self.assertIn("2001:db8::/127\n2001:db8::2/127\n", text)
        self.assertEqual(text.count("Host bits"), 2)
        self.assertIn("No output delivered", text)
        self.assertNotIn("Copied", text)

    def test_real_entrypoint(self):
        for data in [b"", b"::/0\n", b"::1/64\n", b"::/0\n128\n", b"::/38\n64\ny\n",
                     b"::/40\n64\ny\n"]:
            run = subprocess.run(COMMAND, input=data, capture_output=True, timeout=5, check=True)
            self.assertEqual(run.stderr, b"")
            self.assertIn(b"Exiting", run.stdout)
        run = subprocess.run([*COMMAND, "--help"], capture_output=True, timeout=5)
        self.assertEqual(run.returncode, 2)

    @unittest.skipUnless(os.name == "posix", "POSIX signals")
    def test_real_signals(self):
        for sig, status in [(signal.SIGINT, 130), (signal.SIGTERM, 143)]:
            with subprocess.Popen(COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as child:
                try:
                    self.assertTrue(select.select([child.stdout], [], [], 5)[0])
                    self.assertIn(b"Py Subnetter", os.read(child.stdout.fileno(), 1024))
                    child.send_signal(signal.SIGSTOP)
                    deadline = time.monotonic() + 5
                    while True:
                        pid, state = os.waitpid(child.pid, os.WUNTRACED | os.WNOHANG)
                        if pid:
                            self.assertTrue(os.WIFSTOPPED(state))
                            break
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
                    child.send_signal(signal.SIGCONT)
                    child.send_signal(sig)
                    _, errors = child.communicate(timeout=5)
                    self.assertEqual(errors, b"")
                    self.assertEqual(child.returncode, status)
                finally:
                    if child.poll() is None:
                        child.kill()

    @unittest.skipUnless(os.name == "posix", "POSIX helper fixtures")
    def test_faults(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            helper = Path(directory) / "helper"
            plan = app.plan_split(ipaddress.IPv6Network("::/48"), 64)
            for script in ("exit 0", "exit 2", "exec sleep 10", "cat >/dev/null; exec sleep 10"):
                helper.write_text("#!/bin/sh\n" + script + "\n", encoding="ascii")
                helper.chmod(0o700)
                with patch.object(app, "helpers", return_value=[str(helper)]), \
                        patch.object(app, "TIMEOUT", 0.3):
                    start = time.monotonic()
                    self.assertFalse(app.copy(plan))
                    self.assertLess(time.monotonic() - start, 6)
            helper.unlink()
            with patch.object(app, "helpers", return_value=[str(helper)]):
                self.assertFalse(app.copy(SAMPLE))

    def test_helper_recovery(self):
        with patch.object(app, "helpers", return_value=["/missing", "/good"]), \
                patch.object(app, "send_posix", side_effect=[PermissionError(), None]) as send, \
                patch.object(sys, "platform", "linux"), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(app.copy(SAMPLE))
            self.assertEqual(send.call_count, 2)

    def test_linux_desktops(self):
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {}, clear=True), \
                patch.object(app.shutil, "which", side_effect=lambda name: "/bin/" + name):
            self.assertEqual(list(app.helpers()), [])
            os.environ.update(WAYLAND_DISPLAY="wayland-0", DISPLAY=":1")
            self.assertEqual(list(app.helpers()), ["/bin/wl-copy", "/bin/xclip", "/bin/xsel"])

    @unittest.skipUnless(os.name == "posix", "POSIX child cleanup")
    def test_interrupted_transfer(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / "helper"
            helper.write_text("#!/bin/sh\nexec sleep 10\n", encoding="ascii")
            helper.chmod(0o700)
            with patch.object(app, "chunks", side_effect=KeyboardInterrupt()), \
                    self.assertRaises(KeyboardInterrupt):
                app.send_posix([str(helper)], SAMPLE)
            with self.assertRaises(ChildProcessError):
                os.waitpid(-1, os.WNOHANG)

    def test_explicit_answers(self):
        for answer in ("Y", "yEs", "N", "No"):
            output = io.StringIO()
            with patch.object(sys, "stdin", io.StringIO(f"\n   \nmaybe\n {answer} \n")), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(app.confirm("Again?"), answer.startswith(("y", "Y")))
            self.assertEqual(output.getvalue().count("Again? [Y/N]: "), 4)
            self.assertEqual(output.getvalue().count("Error: Enter yes or no."), 1)

    def test_blank_retries_without_side_effects(self):
        split = "192.0.2.0/24\n26\n"
        stages = [
            ("192.0.2.1/24\n", "Host bits are set. Use 192.0.2.0/24?"),
            (split, "Display in terminal?"),
            (split + "n\n", "Export to a file?"),
            ("::/38\n64\ny\n", "Continue with file export?"),
            (split + "n\ny\noriginal\n", "Overwrite 'original'?"),
            (split + "n\nn\n", "Subnet again?"),
            (split + "n\ny\n", "Destination file"),
        ]
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            original = Path("original")
            original.write_bytes(b"keep")
            for before, question in stages:
                prompt = question + (" [Y/N]: " if question.endswith("?") else ": ")
                output = io.StringIO()
                with self.subTest(question=question), patch.object(signal, "signal"), \
                        patch.object(sys, "stdin", io.StringIO(before + "\n  \n\n")), \
                        patch.object(app, "helpers", return_value=[]), \
                        patch.object(app, "chunks") as generate, contextlib.redirect_stdout(output):
                    self.assertEqual(app.main(), 0)
                    self.assertTrue(output.getvalue().endswith(prompt * 4 + "\nExiting.\n"))
                    generate.assert_not_called()
                    self.assertEqual(original.read_bytes(), b"keep")
                    self.assertEqual(list(Path(".").iterdir()), [original])

    def test_export_regression(self):
        run = subprocess.run(COMMAND, input=b"100.64.0.0/10\n32\n\n  \nN\n\nno\n",
                             capture_output=True, timeout=5, check=True)
        self.assertEqual(run.stderr, b"")
        text = run.stdout.decode("ascii").replace("\r\n", "\n")
        self.assertEqual(text.count("Network:"), 1)
        self.assertTrue(text.endswith(
            "Network:            100.64.0.0/10\nNew prefix:         /32\n"
            "Subnets:            4,194,304\nEstimated maximum:  76.00 MiB (79,691,776 bytes)\n"
            "First subnet:       100.64.0.0/32\nLast subnet:        100.127.255.255/32\n\n"
            "Output exceeds the 64 MiB clipboard limit.\n\n" + "Export to a file? [Y/N]: " * 3
            + "\nNo output delivered.\n\n" + "Subnet again? [Y/N]: " * 2))

    def test_size_units(self):
        self.assertEqual(app.format_size(76), "76 bytes")
        self.assertEqual(app.format_size(1030), "1.01 KiB (1,030 bytes)")
        for power, unit in enumerate("KiB MiB GiB TiB PiB EiB ZiB YiB".split(), 1):
            size = 1024 ** power
            self.assertEqual(app.format_size(size), f"1.00 {unit} ({size:,} bytes)")
        maximum = 44 * 2**128
        self.assertEqual(app.format_size(maximum), f"{44 * 2**48:,}.00 YiB ({maximum:,} bytes)")

    @unittest.skipUnless(os.name == "posix", "POSIX helper launch")
    def test_launch_interrupt(self):
        real = subprocess.Popen
        children = []

        def launch(*args, **kwargs):
            child = real(*args, **kwargs)
            children.append(child)
            os.kill(os.getpid(), signal.SIGINT)
            return child

        original = signal.getsignal(signal.SIGINT)
        try:
            with patch.object(subprocess, "Popen", side_effect=launch), self.assertRaises(KeyboardInterrupt):
                app.send_posix(["/bin/sleep", "3"], SAMPLE)
            self.assertIs(signal.getsignal(signal.SIGINT), original)
            self.assertIsNotNone(children[0].returncode)
            self.assertTrue(children[0].stdin.closed)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.stdin.close()
                child.wait(timeout=2)

    @unittest.skipUnless(os.name == "posix", "POSIX helper cleanup")
    def test_cleanup_interrupt(self):
        real_kill = subprocess.Popen.kill
        children = []

        def interrupt_before_kill(child):
            children.append(child)
            os.kill(os.getpid(), signal.SIGINT)
            real_kill(child)

        try:
            with patch.object(subprocess.Popen, "kill", interrupt_before_kill), \
                    patch.object(app, "TIMEOUT", 0.05), self.assertRaises(KeyboardInterrupt):
                app.send_posix(["/bin/sleep", "3"], SAMPLE)
            self.assertIsNotNone(children[0].returncode)
        finally:
            for child in children:
                if child.poll() is None:
                    real_kill(child)
                    child.wait(timeout=2)

    def test_filename_spaces(self):
        with patch.object(sys, "stdin", io.StringIO(" name with spaces  \n")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(app.ask("", preserve_spaces=True), " name with spaces  ")

    @unittest.skipUnless(os.name == "posix", "POSIX helper cleanup")
    def test_cancel_during_failed_reap(self):
        with patch.object(subprocess, "Popen") as start:
            child = start.return_value
            child.stdin = None
            child.poll.return_value = None
            child.kill.side_effect = lambda: os.kill(os.getpid(), signal.SIGINT)
            child.wait.side_effect = subprocess.TimeoutExpired("helper", 2)
            with self.assertRaisesRegex(RuntimeError, "after termination"):
                app.send_posix(["helper"], SAMPLE)

    def test_reap_timeout(self):
        with patch.object(subprocess, "Popen") as start:
            child = start.return_value
            child.stdin = None
            child.poll.return_value = None
            child.wait.side_effect = subprocess.TimeoutExpired("helper", 2)
            with self.assertRaisesRegex(RuntimeError, "after termination"):
                app.send_posix(["helper"], SAMPLE)
            child.kill.assert_called_once()
            child.wait.assert_called_once_with(timeout=2)

    def test_file_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out"
            data = f"192.0.2.0/24\n26\nn\ny\n\n   \n{path}\nn\n"
            with patch.object(app, "helpers", return_value=[]), patch.object(sys, "argv", ["app"]), \
                    patch.object(sys, "stdin", io.StringIO(data)), patch.object(signal, "signal"), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(app.main(), 0)
            self.assertEqual(path.read_bytes(), EXPECTED)

    def test_helper_completion_is_not_paste_verification(self):
        output = io.StringIO()
        with patch.object(app, "copy", return_value=True), contextlib.redirect_stdout(output):
            app.deliver(SAMPLE)
        self.assertIn("Verify by pasting", output.getvalue())
        self.assertNotIn("Copied", output.getvalue())

    def test_relative_windows_root(self):
        with patch.object(sys, "platform", "win32"), patch.dict(os.environ, SystemRoot="relative"):
            self.assertEqual(list(app.helpers()), [])

    def test_windows_delivery(self):
        def read_file(command, *, stdin, check, timeout):
            self.assertTrue(command[0].endswith("clip.exe"))
            self.assertTrue(check)
            self.assertEqual(timeout, 30)
            self.assertEqual(stdin.read(), EXPECTED)
        with patch.object(sys, "platform", "win32"), patch.dict(os.environ, SystemRoot="C:/Windows"), \
                patch.object(subprocess, "run", side_effect=read_file) as run:
            self.assertTrue(app.copy(SAMPLE))
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
