# Py Subnetter project state and recovery

## v1.0.0

[Py Subnetter v1.0.0](https://github.com/daryll-swer/py_subnetter/releases/tag/v1.0.0)
is the first stable release. It runs offline and splits
[one level at a time](README.md#how-it-works). Preserve the [output limits](README.md#output-and-limits),
technical identifiers and MIT notice in both the repository and standalone script.
See [design decisions](docs/DECISIONS.md) and [verified coverage](docs/TESTING.md#platform-coverage).

Use the linked release record to match the annotated tag, full commit and
tree IDs, tested file hashes and review results. If evidence is missing or
differs, stop distribution and repeat the affected checks. Offline, use
the local tests and leave any remote publication claims unverified.

## Resume here

1. Read [AGENTS.md](AGENTS.md). Check the working tree, branch and revision.
   Preserve unrelated work. Trace the relevant [behaviour](docs/ARCHITECTURE.md)
   and [regression case](docs/TESTING.md#regression-checks).
2. Verify the repository, annotated tag, commit and assets against the
   [release runbook](docs/RELEASING.md). Offline, leave remote status open.
3. Resume at the first incomplete step. For each new task record scope,
   protected behaviour, baseline, decisions, results, gaps and next action
   here. Link the relevant pull request or release when available.
