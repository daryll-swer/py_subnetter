# Py Subnetter

As part of my network architecture and consulting work at [Swer Networks](https://www.swernetworks.com/),
I regularly design hierarchical IPv4 and IPv6 addressing plans for clients.

I wanted a tool that would allow me to slice IPv4 and IPv6 prefixes into
smaller subnets, one level at a time, following the hierarchical CIDR
approach I described in my [IPv6 Architecture and Subnetting Guide](https://www.daryllswer.com/ipv6-architecture-and-subnetting-guide-for-network-engineers-and-operators/).

I couldn't find a tool that did exactly what I wanted, so I used AI to develop Py Subnetter around my requirements.

[Download Py Subnetter](https://github.com/daryll-swer/py_subnetter/releases/latest) · [Standalone script](py_subnetter.py) · [Release history](CHANGELOG.md)

## How It Works

Enter a network and a longer prefix length. The script shows a summary
and tries to copy the list automatically if the estimate is at most 64 MiB.
This can replace your clipboard. When the clipboard command reports success,
the split ends. Paste to verify the list. If the paste is wrong, check your
clipboard and repeat the split. There is no manual export option after the
command reports success.

Above 64 MiB, the script skips the clipboard. If copying is skipped, fails
or is unavailable, you can export to a file within the
[output limits](#output-and-limits). For lists estimated at 1 MiB or less,
the fallback first asks `Display in terminal?`. Answer `Y` to display the
list or `N` to reach file export.

## Requirements

CPython 3.14.11 or newer on macOS, Linux or Windows. The single script
runs offline in a terminal. No pip packages or configuration required.

## Getting Started

Use the script from this checkout or download
`py_subnetter.py` and `SHA256SUMS` together from GitHub Releases and
[verify the checksum](docs/TESTING.md#verify-a-download).

```sh
python3 -V
python3 py_subnetter.py
```

On Windows, use `py -V` and `py py_subnetter.py`.

## Usage Example

Enter `192.0.2.0/24`, then `26`. Paste the result into your address plan.

```text
192.0.2.0/26
192.0.2.64/26
192.0.2.128/26
192.0.2.192/26
```

For IPv6, split `2001:db8::/48` into 256 `/56` prefixes. Answer `Y` at
`Subnet again?` and enter one of them, such as `2001:db8:0:100::/56`.
Choose `64` to get 256 `/64` prefixes within that block.

Use `r` to restart or `q` to quit at any prompt. At `[Y/N]` questions,
Enter repeats the question.

## Output and Limits

| Estimated maximum | Delivery |
| --- | --- |
| Up to 1 MiB | Try copying. If unsuccessful, offer terminal display, then file export if display is declined. |
| Above 1 MiB to 64 MiB | Try copying. If unsuccessful, offer file export. |
| Above 64 MiB to 1 GiB | Offer file export directly. |
| Above 1 GiB to 16 GiB | Confirm again before file export. |
| Above 16 GiB | Summary only. |

See [commands and troubleshooting](docs/ARCHITECTURE.md#using-the-script),
[platform test coverage](docs/TESTING.md#platform-coverage), [design decisions](docs/DECISIONS.md)
and [changes](CHANGELOG.md).

## Licence

Copyright (c) 2026 Daryll Swer. Licensed under the [MIT Licence](LICENSE).
The standalone script includes the full notice.

## For AI Agents

Read [AGENTS.md](AGENTS.md), then [PLANS.md](PLANS.md) for recovery.
