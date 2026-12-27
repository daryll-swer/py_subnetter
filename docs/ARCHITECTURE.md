# Architecture and failure boundaries

[Py Subnetter](../py_subnetter.py) owns the complete interactive session.
Importing it defines functions and constants without launching prompts.
The entry point enables production warnings as errors. Full startup checks
belong to the [verification command](TESTING.md).

## Using the script

- Run without application arguments. For isolation from first startup,
  run `python3 -I py_subnetter.py` or `py -I py_subnetter.py` with a trusted
  supported interpreter. Unix `./py_subnetter.py` requires execute permission,
  `env -S` and a suitable `python3` on PATH. Isolation does not restrict file,
  network or clipboard access.
- Enter an explicit numeric CIDR. Dotted masks, scope identifiers and leading
  zeros in lengths are rejected. Confirm the suggested network for host bits
  or answer `N` to retype. Choose a longer prefix such as `26` or `/26`.
  Host prefixes can be generated but cannot be split.
- Use `y`, `yes`, `n` or `no` without regard to case. Blank answers and
  blank filenames repeat the prompt. At repeat, `N` ends the session.
  At file selection `n` is a filename. Spaces around a name are significant.
- The estimate allows 19 bytes per IPv4 row and 44 per IPv6 row. Files
  contain ASCII CIDRs with one LF each. Use an existing directory you
  control. Relative paths and `~/` work. Decline overwrite with `N`.
  Check free space, permissions and hard-link support if saving fails.
  Replacement can change ownership, mode or other metadata.
- macOS uses `pbcopy` and Windows uses `clip.exe`. Linux looks for `wl-copy`
  under Wayland or `xclip` and `xsel` under X11. Nothing is installed.
  SSH may target another clipboard or have none. Verify by pasting even
  after a reported failure. File export works without a desktop.
- Ctrl+C interrupts. On Unix Ctrl+D on an empty line exits and Ctrl+Z
  suspends. Resume with `fg`. A suspended transfer may time out. Forced
  termination can leave a `.subnet-*` stage. Check ownership before cleanup.

## Standalone distribution

The executable begins with the Unix shebang. The SPDX identifier and
complete MIT notice follow as comments, before the module docstring.
This keeps the licence with a single-file download. See
[verification](TESTING.md#check-the-standalone-notice).

## Interpreter startup

The direct entry point requires CPython 3.14.11 or newer. Function definitions
precede the version check. On 3.12 and 3.13 the return annotation of
`_windows_start` references `subprocess` before its global import, even on
Unix. Those interpreters can fail before the minimum-version diagnostic.
See [the compatibility decision](DECISIONS.md#interpreter-support).

Imports never start a session. The script checks the version and argument
count before attempting a handoff. Already isolated execution skips it.
For recognised direct file invocations, replay the original option sequence
and script path with the same interpreter. Prepend `-I` and a private
`-X py_subnetter_reexec` marker so a failed isolation check cannot recurse.
Do not replay wrappers, modules, inline code or a script already read from stdin.

POSIX uses built-in execv before importing application modules. Windows
temporarily searches only CPython’s standard library and DLL directories
while importing `subprocess`. It starts the executable with an argument list and inherited console streams,
then waits for the child status. The waiting parent lets the child handle
console Ctrl+C. Windows inspection mode (-i) requires explicit -I to avoid
a second interactive console in the parent. Missing standard library metadata
also triggers the warning path. A successful handoff transfers session ownership. A child
error never starts a second session. Before handoff, an unsupported launch
or a detected launch failure gives one stderr warning and continues.

This assumes trusted startup and interpreter paths. Environment-only Python
settings can affect the first launch and disappear in the second. Startup
hooks can run twice. Global site configuration and OS environment variables
such as PATH can remain effective. Explicit `-I` avoids the initial plain
startup. No interpreter restart occurs for the interactive restart command.

## From prompt to list

1. Bound each input line and drain oversized input. Parse an explicit numeric
   prefix. Compare the original address with its containing network before
   asking for consent to discard host bits. Reject a host as a parent.
2. For address width W, parent length P and target C require P < C ≤ W.
   Plan 2^(C−P) children, each 2^(W−C) addresses wide. The first starts at
   the parent base. The last starts one child width before the exclusive end.
   Keep the family explicit for low IPv6 values. Use exact integer arithmetic.
3. Multiply the count by the maximum line length before generating anything.
   Only the summary is needed for refused operations. Limits are inclusive.
4. Iterate [ipaddress subnets](https://docs.python.org/3.15/library/ipaddress.html)
   in address order. Encode groups of at most 4,096 rows. Check the count
   on exhaustion. Memory for streaming is bounded by the batch size.
5. Return to the repeat prompt after success, refusal or a recoverable failure.
   A normal exit code describes the session. Read the operation message for
   delivery status. EOF exits with 0, Ctrl+C with 130, invalid arguments with
   2 and fatal session errors with 1. On Unix handled SIGTERM exits with 143.

## Input and session control

`ask()` accepts up to 4,096 characters including the newline when present.
It reads up to 4,097 to detect overflow and drains longer lines. Tabs and
other non-printable characters produce an error before the prompt repeats. Parent lengths range
from 0 to 31 for IPv4 and 0 to 127 for IPv6. A child must be longer than its
parent and can reach 32 or 128 respectively. Lengths use ASCII decimal digits.

All six questions use `confirm()`. Blank input repeats the same prompt.
Invalid replies produce an explanation. EOF exits the session.

| Decision | Yes | No |
| --- | --- | --- |
| Use the suggested network | Accept the network | Retype the parent |
| Display in terminal | Print the list | Offer file export |
| Export to a file | Proceed to size or filename checks | Skip delivery |
| Continue above 1 GiB | Ask for a filename | Cancel export |
| Overwrite an existing file | Proceed to file checks | Keep the original |
| Subnet again | Ask for a new parent | End the session |

At file selection, Enter or spaces alone repeat the prompt silently. Keep spaces in
a nonblank filename. Ordinary replies are trimmed. Match bare commands
case-insensitively before domain validation, including at file selection.
Use an explicit path such as `./restart` to use a command word as a filename.

- `r` or `restart` raises `RestartRequested`. The main loop starts at the
  parent with no retained input, recursion, repeat question or second banner.
- `q`, `quit` or `exit` raises `QuitRequested` and uses the normal EOF exit
  path. No later prompt runs.

Commands apply at prompts only. Retrying a question never repeats delivery.
Overwrite confirmation precedes staging. Neither command can undo a clipboard
attempt or a completed file. Rounded binary sizes are for display only.
Prompts use ASCII. Paths and system messages can contain Unicode.

## External boundaries

The user's terminal, desktop and chosen filesystem are trusted locally.
Treat typed text as data. Pass argument vectors directly to clipboard helpers.
Linux relies on a trusted PATH and desktop environment. Windows trusts the
local drive-qualified SystemRoot supplied by the launching environment.
Helper success proves
process completion only. A paste test verifies actual contents. Linux selection
ownership can require a helper to outlive its launcher.

On POSIX, non-blocking writes and process wait share a 30-second deadline
per helper. Defer SIGINT and SIGTERM until safe checkpoints during transfer
or after cleanup. The OS process launch itself cannot be interrupted reliably. Detect failed writes and kill and reap an unfinished direct child.
Allow two extra seconds for reaping after a kill. A kernel-stalled child
can survive that wait. Report a fatal error rather than block the session.
Windows uses a temporary input file to avoid blocking on writes to a pipe.
This can put prefixes on disk. Its 30-second timeout covers helper execution
after staging. Neither path guarantees rollback of clipboard contents.

File export checks estimated free space, writes beside the destination and
flushes and synchronises before publication. New files use hard-link creation
to exclude collisions. Confirmed overwrites recheck identity, size and mtime
before replacing. Final symlinks and non-regular entries are refused.
A concurrent writer can race the last check. This is for user-controlled
directories, not hostile shared storage. Atomic visibility depends on the
filesystem. No promise of power-loss durability or metadata preservation.

Cleanup runs on normal unwinding. After publication a subsequent interruption
can obscure success. Inspect the destination before retrying. SIGKILL cannot
run cleanup. The program never sweeps unrelated temporary files.
