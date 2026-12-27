# Py Subnetter design decisions

## One operation, one level

An address plan needs a list that can be pasted directly into a configuration.
Split one parent into all equal children at one longer length. Repeat with
any child to descend another level. Automatic recursion, host reservations
or intermediate groups would change that list. Confirm host bits because
silently moving the base address can select an unintended network.

## Standalone execution and delivery

Three prototypes established the interactive copy workflow. A clipboard
package complicated offline use, so the script calls existing native helpers.
Keep imports free of prompts so tests can exercise each function directly.

Holding an entire list in memory made large operations expensive. A fixed
row cap ignored different line lengths. Estimate bytes before generating
bounded batches. Limit helper writes and waits, and ask users to verify
by pasting because helper completion cannot establish clipboard contents.
Stage file writes beside the destination because direct truncation can
destroy an existing file if generation fails.

## Prefixes and resource limits

Prefix notation references include [RFC 4632 §3.1](https://www.rfc-editor.org/rfc/rfc4632#section-3.1),
[RFC 4291 §2.3](https://www.rfc-editor.org/rfc/rfc4291#section-2.3) and
[RFC 5952 §4](https://www.rfc-editor.org/rfc/rfc5952#section-4).
Use Python's compressed lowercase network representation, including mixed
IPv6 output for mapped forms such as `::ffff:192.0.2.0/128`. The input grammar accepts only explicit, unscoped CIDRs.

The [limits](../README.md#output-and-limits) protect terminal responsiveness,
desktop memory and disk space. A conservative estimate avoids a second pass
and can refuse a list whose actual size would fit. Never enumerate before
preflight. Keep integer arithmetic even for a full IPv6 address space.
POSIX pipes need backpressure and bounded cancellation. Windows uses disk
staging to avoid a blocking pipe. See [failure boundaries](ARCHITECTURE.md#external-boundaries).

## Prompt behaviour

An empty answer used to decline export silently or start another operation.
Both were easy mistakes. All six questions now require explicit confirmation.
Blank destinations retry without discarding the split. Earlier input loops
could trap users at a prefix prompt until an interrupt. Centralise quit and
restart in `ask()` before validation. Unwind one operation for restart and
the whole session for quit. This avoids stale dependent values and recursion.
Reserve bare command words even during file selection. Use `./quit` or
`./r` for literal names. Keep `n` as a negative answer only at confirmations.

## Interpreter support

CPython 3.14.11 is the oldest patch verified in the
[compatibility comparison](TESTING.md#python-compatibility). Earlier
3.14 patches were not tested. The bootstrap uses
[deferred annotations](https://docs.python.org/3.14/whatsnew/3.14.html#pep-649-pep-749-deferred-evaluation-of-annotations).
Changing the guard alone cannot support older series.

Attempt isolation once for ordinary direct script launches. Warn and continue
if the handoff fails before launch so a usable interpreter remains available.
Use a Windows child because argument handling differs from Unix exec.
Replaying a wrapper could repeat side effects. Explicit `-I` ignores
`PYTHON*` environment variables and excludes the user site and implicit
script directory from first startup. Global site configuration and OS
settings such as PATH can still apply. See [startup](ARCHITECTURE.md#interpreter-startup)
and [Python isolated mode](https://docs.python.org/3.14/using/cmdline.html#cmdoption-I).

## Distribution

Keep the full [MIT notice](../LICENSE) in the script because it travels
alone. Preserve the executable shebang on line one. Apply
[SemVer](https://semver.org/spec/v2.0.0.html) to the documented terminal
contract, including reserved names, defaults, output and limits. Changes to
those behaviours can break an existing workflow even if no functions change.
