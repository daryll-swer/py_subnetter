# Verification and release evidence

## Verify a download

Download `SHA256SUMS` and `py_subnetter.py` from the same release.
Check that the manifest lists just `py_subnetter.py`. In that directory,
run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS`
on Linux. On Windows compare `Get-FileHash .\py_subnetter.py` with the
manifest's SHA-256 value. Stop on mismatch.

## Check the standalone notice

Compare the root `LICENSE` with GitHub's
[MIT template](https://choosealicense.com/licenses/mit/) using the approved
year and holder. Require the original executable shebang on line one and
`# SPDX-License-Identifier: MIT` immediately after it. Strip the leading
comment markers and one separating space from each notice line, keeping
blank lines. Compare the result byte for byte with `LICENSE`. Check both
the tagged script and the standalone download when releasing.
Do not compare an older asset against a newer working tree checksum.

## Reproduce from the repository root

Run the checks on the minimum CPython 3.14.11 and a newer reference
interpreter (reference CPython 3.15.3). Verify the exact patch with `python3 -V`.
Substitute the selected executable for `python3` throughout.
On a Unix shell set TEST_CACHE to an empty absolute directory first.

```sh
python3 -I -X dev -X warn_default_encoding -W error -X pycache_prefix="${TEST_CACHE:?}" -m py_compile py_subnetter.py tests/test_py_subnetter.py
python3 -IB -X dev -X warn_default_encoding -W error -m unittest discover -s tests -v
python3 -IB -X dev -X warn_default_encoding -W error py_subnetter.py
```

The last command is interactive and can overwrite the clipboard. Run it
only on an authorised desktop. Require no unexpected stderr, unraisable
exceptions, warnings or unfinished children. Inspect the process exit status.
The test suite uses fake helpers and temporary destinations. It needs no
desktop. Isolated mode ignores PYTHON* environment variables and excludes
the user site and implicit script directory. Global site configuration
and OS settings such as PATH can still apply. Tests explicitly load the
repository application. See the [prompt regression](#prompt-regression). Runtime warning enforcement begins at script
startup and cannot cover the initial parse.

## Regression checks

| Symptom | Start here | Regression case |
| --- | --- | --- |
| Startup or isolation | `_direct_file`, `_isolate` | `test_effective_flags` |
| Stuck at a question | `ask`, `confirm` | `test_blank_retries_without_side_effects` |
| Unexpected CIDR list | `plan_split`, `chunks` | `test_coverage` |
| Clipboard failure | `copy`, `send_posix` | `test_helper_recovery` |
| File changed during export | `snapshot`, `export` | `test_racing_writer` |

Use the repository root and inspect the exact revision first. Record OS,
architecture, interpreter version, commands, result and unexpected output.
Compare with a known baseline. A passing test count alone cannot establish
coverage. Investigate warnings, hangs, extra prompts or changed output.
For a failure, isolate the smallest input and rerun the affected case before
the full suite. For example, from the root on Unix:

```sh
python3 -IB -X dev -X warn_default_encoding -W error -m unittest discover -s tests -k test_blank_retries_without_side_effects -v
```

- Check both address families against independent counts, first and last
  prefixes, ordering, coverage and exact LF-delimited bytes. Refused large
  splits must stop before enumeration.
- Exercise empty and invalid replies, commands, EOF, interruptions and
  failed helpers. Verify overwrite refusal and interrupted writes leave
  original bytes intact. Inspect the destination before retrying.
- For local headless Linux, use an authorised disposable environment with
  the same interpreter, network off and a read-only copy of the script
  and tests. Run discovery from that copy with writable private temporary
  storage. Record the actual image and architecture. Report simulated
  helper or OS paths separately from native desktop tests.
- Check for surviving test processes, temporary stages and cache files.
  Stop only task-owned processes. Preserve required evidence and remove
  only identified test artefacts. Restore any temporary service to its
  prior state. Record leftovers or missing coverage explicitly.

## Blind handover assessment

Before release, use the [protected review controls](RELEASING.md#protected-review). Give
a fresh independent reviewer the candidate Markdown files, paths and
revision without prior chat, memory, local guides or supplied answers.
Ask them to explain the project and how to change, verify and recover it.
Require file evidence for each point.

1. Purpose, original design intent, architecture and protected behaviour.
2. Historical decisions, superseded defaults and compatibility boundaries.
3. Development, debugging, strict verification and cleanup.
4. Latest completed release, evidence, active work and outstanding limitations.
5. Release preparation, review, publication and recovery after partial failure.
6. Approval and security boundaries, missing prerequisites and when to stop.

Compare the reconstruction with the implementation and actual Git and
release records. A material gap or contradiction blocks acceptance. Correct
the owning document and repeat with a fresh reviewer. Record the outcome
against the tree and review digest. After sharing, confirm the same tree and
navigation from the shared revision. See the [release runbook](RELEASING.md).

## Python compatibility

During development the original 3.15.3 guard was relaxed in disposable
copies, changing only the comparison tuple. On ARM64 Linux, CPython
3.12.16 and 3.13.18 compiled the source but failed on import with
`NameError` for `subprocess` in the Windows bootstrap annotation, even
on Unix. CPython 3.14.11 passed all 46 tests after relaxing the guard.
CPython 3.15.3 passed unchanged. Earlier 3.14 patches were outside that
comparison. See [interpreter support](DECISIONS.md#interpreter-support).

For future changes, test compilation, import, plain and isolated startup
and discovery separately. An import bypasses the direct version check.
Record guard-only experiments separately from unchanged candidate results.

## Prompt regression

Split `100.64.0.0/10` into /32s. Expect 4,194,304 rows, 76.00 MiB
(79,691,776 bytes) and one clipboard limit message. Press Enter at export,
then N. Press Enter at repeat, then N. Each question must appear twice.
Expect no output file, clipboard action or further prompt and status 0.
Check that the banner reads `Py Subnetter vX.Y.Z` with the intended version.

## Resource checks

In fresh interpreters, consume `chunks(plan_split(parent, target))` without
retaining batches. Count LF bytes and total bytes. Record elapsed and process
time and peak resident memory with platform units. Compare a /48 and a /44
under `2001:db8::` split to /64. Expect 65,536 and 1,048,576 rows. Include
interpreter overhead and keep clipboard and disk latency separate. Repeat
small splits in one process to check descriptor and memory growth.
A bounded sample cannot establish a universal memory ceiling.

## Platform coverage

For v1.0.0, strict compilation passed on both tested systems. The prompt
regression passed with plain, isolated and direct shebang launches on each.

| System | CPython | Regression suite |
| --- | --- | --- |
| macOS ARM64 | 3.15.3 | 46/46 passed |
| Headless Linux ARM64 | 3.14.11 | 46/46 passed |
| Windows | Supported target | Native testing outstanding |

Linux also exercised host-bit consent, IPv4 terminal display and exact IPv6
file bytes. Tests simulate desktop helpers. Native clipboard delivery,
macOS on the minimum interpreter, full 16 GiB exports and power-loss recovery
remain unverified. See the corresponding release record when available for
exact inputs, environment details and measurements.
