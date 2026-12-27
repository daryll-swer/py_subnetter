#!/usr/bin/env -S python3 -I
# SPDX-License-Identifier: MIT
#
# MIT License
#
# Copyright (c) 2026 Daryll Swer
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Interactive, single-level IPv4 and IPv6 subnet calculator."""

import sys


def _windows_start(command: list[str]) -> subprocess.Popen[bytes]:
    """Start the isolated child with Windows quoting and inherited console I/O."""
    # A waiting interpreter launched with -i would open a second, unisolated
    # console on SystemExit. Require explicit -I for that diagnostic mode.
    if sys.flags.inspect or sys.flags.interactive:
        raise ValueError("Windows interactive inspection requires explicit -I")
    # Limit bootstrap imports to CPython's own library and extension directories.
    # Removing just the script directory would leave PYTHONPATH in effect.
    library = getattr(sys, "_stdlib_dir", None)
    if not library:
        raise ImportError("cannot locate the CPython standard library")
    original = sys.path[:]
    try:
        sys.path[:] = [library, sys.base_exec_prefix + "\\DLLs"]
        import subprocess
    finally:
        sys.path[:] = original
    return subprocess.Popen(command)


def _direct_file(argv: list[str]) -> bool:
    """Replay only a recognised interpreter option prefix and this one script."""
    if __spec__ is not None or len(argv) < 2 or argv[-1] in ("", "-") or argv[-1] != sys.argv[0]:
        return False
    # A runpy wrapper can replace argv[0] while leaving its own filename in
    # orig_argv. Reject other entry points even if the final argument matches.
    i = 1
    while i < len(argv) - 1:
        arg = argv[i]
        if arg == "--":
            return i == len(argv) - 2
        if arg == "--check-hash-based-pycs":
            i += 2
            continue
        if not arg.startswith("-") or len(arg) < 2:
            return False
        for index, flag in enumerate(arg[1:], start=1):
            if flag in "WX":
                # Both -BWerror and -BW error are valid.
                if index == len(arg) - 1:
                    i += 1
                break
            if flag not in "bBdEiIOPqRsStuvVx":
                return False
        i += 1
    return i == len(argv) - 1 and not argv[-1].startswith("-")


def _isolate() -> None:
    """Attempt one handoff for direct script launches before application imports."""
    if sys.flags.isolated:
        return

    # Only replay interpreter options from direct file invocations. Replaying
    # a wrapper, -m or -c could execute unrelated code a second time.
    argv = sys.orig_argv
    if _direct_file(argv) and sys.executable and "py_subnetter_reexec" not in sys._xoptions:
        command = [sys.executable, "-I", "-X", "py_subnetter_reexec", *argv[1:]]
        try:
            if sys.platform == "win32":
                child = _windows_start(command)
            else:
                # Use the built-in module before importing anything from disk.
                import posix
                posix.execv(sys.executable, command)
        except (OSError, ValueError, ImportError, AttributeError) as exc:
            reason = repr(exc)
        else:
            # Never retry the session after a successful spawn. Ctrl+C reaches
            # both console processes. Let the interactive child own cleanup.
            while True:
                try:
                    raise SystemExit(child.wait())
                except KeyboardInterrupt:
                    continue
    else:
        reason = "unsupported launch or isolation already attempted"
    print(f"Warning: Continuing without Python isolation ({reason}). "
          "For isolated startup, run python3 -I py_subnetter.py or, on Windows, py -I py_subnetter.py.", file=sys.stderr)


if __name__ == "__main__":
    if sys.version_info < (3, 14, 11):
        sys.exit("Py Subnetter requires Python 3.14.11 or newer.")
    if len(sys.argv) != 1:
        print("Run without arguments for interactive subnetting.", file=sys.stderr)
        sys.exit(2)
    _isolate()

import warnings

if __name__ == "__main__":
    warnings.simplefilter("error")

import ipaddress
import os
import re
import shutil
import selectors
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import batched
from pathlib import Path, PureWindowsPath
from types import FrameType
from typing import BinaryIO

__version__ = "1.0.0"
CLIP_LIMIT = 64 << 20
SCREEN_LIMIT = 1 << 20
CONFIRM_SIZE = 1 << 30
FILE_LIMIT = 16 << 30
TIMEOUT = 30
type Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class QuitRequested(Exception):
    """The operator explicitly ended the interactive session."""


class RestartRequested(Exception):
    """Discard only the current operation and return to the parent prompt."""


def ask(prompt: str, *, preserve_spaces: bool = False) -> str:
    """Read one bounded response, recognising quit and restart before validation."""
    while True:
        print(prompt, end="", flush=True)
        line = sys.stdin.readline(4097)
        if not line:
            raise EOFError
        if len(line) > 4096:
            while line and not line.endswith("\n"):
                line = sys.stdin.readline(4097)
            print("Error: Input too long.")
        elif line.removesuffix("\n").isprintable():
            # Match only bare commands. Preserve filename spaces and explicit paths.
            reply = line.removesuffix("\n") if preserve_spaces else line.strip()
            command = reply.lower()
            if command in ("q", "quit", "exit"):
                raise QuitRequested
            if command in ("r", "restart"):
                raise RestartRequested
            return reply
        else:
            print("Error: Control characters are not accepted.")


def confirm(prompt: str) -> bool:
    """Wait for an explicit answer without changing state on blank input."""
    while True:
        reply = ask(prompt + " [Y/N]: ").lower()
        if reply in ("y", "yes", "n", "no"):
            return reply in ("y", "yes")
        if reply:
            print("Error: Enter yes or no.")


def length(text: str) -> int:
    """Accept unambiguous ASCII decimal lengths, including zero."""
    if not re.fullmatch(r"0|[1-9][0-9]{0,2}", text):
        raise ValueError("Use a decimal prefix length without leading zeros.")
    return int(text)


def parse_parent(text: str) -> tuple[Network, bool]:
    """Return the containing network and whether confirmation is needed."""
    address, separator, bits = text.partition("/")
    if not separator or "%" in address:
        raise ValueError("Enter an unscoped address with an explicit /length.")
    prefix = length(bits)
    try:
        ip = ipaddress.ip_address(address)
        network = ipaddress.ip_network((ip, prefix), strict=False)
    except ValueError as exc:
        raise ValueError("Invalid address or prefix length.") from exc
    if prefix == network.max_prefixlen:
        raise ValueError("A host prefix cannot be subdivided.")
    return network, ip != network.network_address


@dataclass(frozen=True, slots=True)
class Plan:
    """Constant-size preflight information, even for ::/0 to /128."""

    parent: Network
    target: int
    count: int
    maximum: int
    first: str
    last: str


def plan_split(parent: Network, target: int) -> Plan:
    """Validate a strict subdivision before constructing any iterator."""
    if not parent.prefixlen < target <= parent.max_prefixlen:
        raise ValueError("Choose a longer prefix within the displayed range.")
    count = 1 << (target - parent.prefixlen)
    size = 1 << (parent.max_prefixlen - target)
    start = int(parent.network_address)
    # Keep low IPv6 addresses in their original family, including ::/128.
    family = type(parent)
    first = family((start, target))
    last = family((start + parent.num_addresses - size, target))
    # Longest unscoped CIDR plus a single LF, encoded as ASCII.
    maximum = count * (19 if parent.version == 4 else 44)
    return Plan(parent, target, count, maximum, str(first), str(last))


def chunks(plan: Plan) -> Iterator[bytes]:
    """Emit bounded batches and reject incomplete generation."""
    count = 0
    rows = map(str, plan.parent.subnets(new_prefix=plan.target))
    for group in batched(rows, 4096):
        count += len(group)
        yield ("\n".join(group) + "\n").encode("ascii")
    if count != plan.count:
        raise RuntimeError("Generated subnet count disagrees with preflight.")


def helpers() -> Iterator[str]:
    """Prefer the active desktop. Use system locations on macOS and Windows."""
    if sys.platform == "darwin":
        yield "/usr/bin/pbcopy"
    elif sys.platform == "win32":
        root = os.environ.get("SystemRoot")
        if root and PureWindowsPath(root).is_absolute() and re.fullmatch(r"[A-Za-z]:", PureWindowsPath(root).drive):
            yield str(PureWindowsPath(root) / "System32" / "clip.exe")
    elif sys.platform.startswith("linux"):
        names = []
        if os.environ.get("WAYLAND_DISPLAY"):
            names.append("wl-copy")
        if os.environ.get("DISPLAY"):
            names.extend(("xclip", "xsel"))
        for name in names:
            path = shutil.which(name)
            if path and os.path.isabs(path):
                yield path


def send_posix(command: list[str], plan: Plan) -> None:
    """Stream with backpressure. communicate() can discard broken-pipe errors."""
    deadline = time.monotonic() + TIMEOUT

    # Defer cancellation across launch, transfer and cleanup. Poll frequently
    # enough to stay responsive without interrupting child ownership changes.
    pending_signal = None

    def defer(signum: int, frame: FrameType | None) -> None:
        nonlocal pending_signal
        pending_signal = signum

    def check_cancel() -> None:
        if pending_signal == signal.SIGINT:
            raise KeyboardInterrupt
        if pending_signal == signal.SIGTERM:
            raise SystemExit(128 + signal.SIGTERM)

    def interval() -> float:
        check_cancel()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, TIMEOUT)
        return min(remaining, 0.1)

    previous = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, defer)
        child = subprocess.Popen(command, stdin=subprocess.PIPE, bufsize=0)
        try:
            check_cancel()
            if child.stdin is None:
                raise RuntimeError("Missing clipboard pipe.")
            with child.stdin as pipe, selectors.DefaultSelector() as events:
                os.set_blocking(pipe.fileno(), False)
                events.register(pipe, selectors.EVENT_WRITE)
                for block in chunks(plan):
                    pending = memoryview(block)
                    while pending:
                        if not events.select(interval()):
                            continue
                        written = pipe.write(pending)
                        if written is None:
                            continue
                        if not written:
                            raise BrokenPipeError("Clipboard pipe closed.")
                        pending = pending[written:]
            while child.poll() is None:
                delay = interval()
                try:
                    child.wait(timeout=delay)
                except subprocess.TimeoutExpired:
                    continue
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, command)
        finally:
            # Popen.__exit__ can wait indefinitely. Bound cleanup separately.
            if child.stdin is not None:
                child.stdin.close()
            if child.poll() is None:
                child.kill()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError("Clipboard helper did not exit after termination.") from exc
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        # A fatal cleanup failure must remain visible even on cancellation.
        if not isinstance(sys.exception(), RuntimeError):
            check_cancel()


def copy(plan: Plan) -> bool:
    """Try clipboard helpers. No success claim on uncertain delivery."""
    if plan.maximum > CLIP_LIMIT:
        print("Output exceeds the 64 MiB clipboard limit.")
        return False
    options = {"xclip": ["-selection", "clipboard"], "xsel": ["--clipboard", "--input"]}
    attempted = False
    for path in helpers():
        attempted = True
        command = [path, *options.get(Path(path).name, [])]
        try:
            if sys.platform == "win32":
                # Avoid a synchronous Windows pipe write outside the timeout.
                with tempfile.TemporaryFile() as stream:
                    write_chunks(plan, stream)
                    stream.seek(0)
                    subprocess.run(command, stdin=stream, check=True, timeout=TIMEOUT)
            else:
                send_posix(command, plan)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"Warning: Clipboard helper failed ({exc}). Clipboard contents uncertain.")
            continue
        return True
    if not attempted:
        print("Clipboard unavailable for this operation.")
    return False


def write_chunks(plan: Plan, stream: BinaryIO) -> None:
    """Write complete batches or fail before publication."""
    for block in chunks(plan):
        if stream.write(block) != len(block):
            raise OSError("Incomplete file write.")


def snapshot(path: Path) -> os.stat_result | None:
    """Inspect the directory entry without following a final symlink."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError("Destination must be a regular file.")
    return info


def export(plan: Plan, path: Path) -> bool:
    """Stage beside the destination. Never truncate the existing file."""
    if plan.maximum > FILE_LIMIT:
        raise ValueError("Output exceeds 16 GiB.")
    original = snapshot(path)
    if original:
        print("File already exists.")
        if not confirm(f"Overwrite {str(path)!r}?"):
            return False
    if shutil.disk_usage(path.parent).free < plan.maximum:
        raise OSError("Insufficient free space for the estimated maximum.")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".subnet-",
                                     delete_on_close=False) as stream:
        write_chunks(plan, stream)
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()
        if original is None:
            # Hard-link creation fails atomically if another writer got there first.
            os.link(stream.name, path)
        else:
            current = snapshot(path)
            if (current is None or not os.path.samestat(original, current)
                    or original.st_mtime_ns != current.st_mtime_ns
                    or original.st_size != current.st_size):
                raise OSError("Destination changed. Replacement cancelled.")
            os.replace(stream.name, path)
    return True


def format_size(size: int) -> str:
    """Show binary units alongside the exact preflight bound."""
    if size < 1024:
        return f"{size} bytes"
    units = ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB", "ZiB", "YiB")
    exponent = min((size.bit_length() - 1) // 10, len(units))
    scale = 1 << (10 * exponent)
    # Round to hundredths without losing precision on large IPv6 splits.
    whole, fraction = divmod((size * 100 + scale // 2) // scale, 100)
    return f"{whole:,}.{fraction:02d} {units[exponent - 1]} ({size:,} bytes)"


def deliver(plan: Plan) -> None:
    """Present the summary and select a destination before enumeration."""
    print()
    for label, value in (
        ("Network:", plan.parent), ("New prefix:", f"/{plan.target}"),
        ("Subnets:", f"{plan.count:,}"), ("Estimated maximum:", format_size(plan.maximum)),
        ("First subnet:", plan.first), ("Last subnet:", plan.last),
    ):
        print(f"{label:<20}{value}")
    print()
    if plan.maximum > FILE_LIMIT:
        print("Output exceeds 16 GiB. Choose a smaller split.")
        return
    if copy(plan):
        print(f"Clipboard command completed for {plan.count:,} subnets. Verify by pasting.")
        return
    print()
    if plan.maximum <= SCREEN_LIMIT and confirm("Display in terminal?"):
        for block in chunks(plan):
            sys.stdout.write(block.decode("ascii"))
        sys.stdout.flush()
        return
    if not confirm("Export to a file?"):
        print("\nNo output delivered.")
        return
    if plan.maximum > CONFIRM_SIZE:
        print("Estimated output exceeds 1 GiB.")
        if not confirm("Continue with file export?"):
            print("\nExport cancelled.")
            return
    while True:
        name = ask("Destination file: ", preserve_spaces=True)
        if name.strip():
            break
    try:
        path = Path(name).expanduser()
    except RuntimeError:
        print("Error: Cannot expand home directory.")
        return
    try:
        if export(plan, path):
            print(f"\nWrote {plan.count:,} subnets to {str(path)!r}.")
        else:
            print("\nExport cancelled.")
    except OSError as exc:
        print(f"Error: Export failed ({exc!r}). Check the destination before retrying.")


def prompt_plan() -> Plan:
    """Keep valid parent input while correcting a target length."""
    while True:
        try:
            parent, changed = parse_parent(ask("Enter the prefix to subnet: "))
        except ValueError as exc:
            print(f"Error: {exc}")
            continue
        if not changed or confirm(f"Host bits are set. Use {parent}?"):
            break
    while True:
        try:
            raw = ask(f"New prefix length ({parent.prefixlen + 1}-{parent.max_prefixlen}): ")
            return plan_split(parent, length(raw.removeprefix("/")))
        except ValueError as exc:
            print(f"Error: {exc}")


def terminate(signum: int, frame: FrameType | None) -> None:
    """Unwind active file and process contexts on a termination request."""
    raise SystemExit(128 + signum)


def main() -> int:
    """Run until cancellation, EOF or a fatal session error."""
    signal.signal(signal.SIGTERM, terminate)
    try:
        print(f"Py Subnetter v{__version__}")
        print("Commands: R/Restart to start over, Q/Quit/Exit to quit.\n")
        while True:
            try:
                deliver(prompt_plan())
                print()
                if not confirm("Subnet again?"):
                    return 0
            except RestartRequested:
                print("Restarting.")
    except (QuitRequested, EOFError):
        print("\nExiting.")
        return 0
    except KeyboardInterrupt:
        print("\nInterrupted. Check any output in progress before retrying.")
        return 130
    except (OSError, RuntimeError) as exc:
        print(f"Error: Session failed ({exc!r}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
