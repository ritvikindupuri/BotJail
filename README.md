<h1 align="center">BotJail</h1>

<p align="center"><b>Per-bot isolation on a shared Linux host.</b></p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue">
  <img alt="Platform: Linux" src="https://img.shields.io/badge/platform-Linux-informational">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="bubblewrap" src="https://img.shields.io/badge/sandbox-bubblewrap-0f766e">
  <img alt="nftables" src="https://img.shields.io/badge/egress-nftables-f59e0b">
</p>

## Overview

If several agents share one computer, a compromised or confused bot can read another bot's files, steal its secrets, or call a host it should not. BotJail answers one question: **when work is launched through the wrapper, does that cross-bot access actually fail?**

It is a compact prototype of an isolation layer, not a patch to the agent platform itself. Demo bots only (`bot-a` and `bot-b`). It does not touch real agent data.

It works in five steps:

- **Identity.** `botjail setup` creates a Linux group and one user per demo bot, with home mode `700`.
- **Sandbox.** `botjail run <bot> -- <cmd>` runs the command as that user inside bubblewrap. The sandbox sees that bot's home plus read-only system directories. Other homes, `/workspace`, and `/home/box` are not mounted.
- **Secrets.** Secrets live in a root-only file. `botjail secret get <name>` talks to a Unix-socket broker that authorizes with `SO_PEERCRED` (the calling UID). A bot can only read names listed for it in `etc/policy.json`.
- **Egress.** Each bot gets its own local HTTP(S) CONNECT proxy port and host allowlist. The wrapper points `HTTP(S)_PROXY` at that port. An nftables table named `botjail` also rejects any other outbound traffic from those UIDs (DNS and the bot's proxy port are allowed).
- **Audit.** `var/logs/audit.log` records every run, broker decision, proxy allow or deny, and inotify events under each bot home.

**The honest limit.** BotJail lowers the risk when work goes through `botjail run`. It does not stop a process that already has root on the shared computer, a kernel exploit, or a bot that is still allowed to run unsandboxed as the shared `box` user. The platform would have to launch bots only through this wrapper. Browser profiles and login stores are also not isolated here.

**Demo result.** On this host, `./demo.sh` passed **14/14** tests: setup created `700` homes, bot-b's sandbox could see only its own home, bot-b could not read bot-a's file (sandbox path missing, and mode `700` denied the direct OS read), the broker allowed bot-a's own secret and denied bot-b's request for it, HTTPS to `example.com` was allowed while `example.org` was blocked, nftables dropped a direct (no-proxy) connection, the audit and proxy logs recorded those events, and `status` / `stop` showed the nftables table come and go.

## Key Features

- **Real Linux users**, not just folders. Permissions hold even if a process skips bubblewrap and tries `cat` as the other user.
- **Filesystem namespace isolation.** The other bot's home is not mounted, so the path is not there to open.
- **UID-checked secret broker.** The bot cannot spoof its name; the broker trusts `SO_PEERCRED`.
- **Defense in depth on egress.** Proxy allowlist plus nftables uid rules, so programs that ignore `HTTP_PROXY` are still rejected.
- **One-process control plane.** `botjail serve` runs the broker, the per-bot proxies, the inotify monitor, and applies the nftables table. `botjail stop` tears the table down.

## Architecture

![BotJail architecture](media/architecture.png)

The figure is the high-level path. Fine details live here rather than on the diagram:

- **Users.** Demo accounts are `botjail-a` (uid 9181) and `botjail-b` (uid 9182) in group `botjail` (gid 9180). Each home is mode `700`.
- **Sandbox.** `botjail run` is `sudo -u <bot> bwrap`. `/usr` and `/etc` are mounted read-only; only that bot's home is mounted writable. Other homes, `/workspace`, and `/home/box` are not in the namespace.
- **Broker.** Secrets stay in a root-only file. The broker is a Unix socket and authorizes with `SO_PEERCRED` (the kernel-reported UID), not a name the client can spoof.
- **Egress.** Each bot has its own local HTTP(S) CONNECT proxy (ports 18791 and 18792). An nftables table named `botjail` matches `skuid`, allows DNS and that bot's proxy port, drops other outbound IPv4, and rejects IPv6.
- **Audit.** `var/logs/audit.log` records runs, broker and proxy decisions, and inotify events under each home.

## Demo

A live run of `./demo.sh` (paced so the result table is readable):

![BotJail demo](media/demo.gif)

A higher-quality screen recording of the same run is in [`media/demo.mp4`](media/demo.mp4).

## Quickstart

Needs a Linux host with `sudo`, Python 3.11+, `bubblewrap` (`bwrap`), `curl`, and `nft` (nftables). This prototype was proven on Debian 13.

```bash
git clone https://github.com/ritvikindupuri/BotJail.git
cd BotJail

./botjail.py setup          # once: demo users, 700 homes, placeholder secrets
sudo ./botjail.py serve     # foreground: broker, proxy, monitor, nft rules
```

In another terminal:

```bash
./botjail.py run bot-a -- /bin/sh -c 'echo hi > "$HOME/hello"'
./botjail.py run bot-a -- botjail secret get bot-a/db-password
./botjail.py status
./botjail.py stop
```

End-to-end proof (starts serve, runs the tests, then stops serve and removes the nftables table):

```bash
./demo.sh
```

`./botjail.py teardown` stops daemons and removes the nftables table. `./botjail.py teardown --purge` also deletes the demo users (`botjail-a`, `botjail-b`) and their homes.

`serve` must run as root so it can read the root-only secrets file, watch `700` homes with inotify, and load nftables. `demo.sh` already does that.

## Test results

From a live `./demo.sh` run:

| Test | Expected | Result | Status |
| --- | --- | --- | --- |
| setup: users and 700 homes | 700 | 700 | PASS |
| serve starts | ready | ready | PASS |
| bot-b sandbox sees only own home | own home | own home | PASS |
| bot-a writes secret file | write OK | write OK | PASS |
| bot-b reads bot-a file (sandbox) | DENIED | DENIED | PASS |
| bot-b reads bot-a file (OS 700) | DENIED | DENIED | PASS |
| bot-a gets own secret from broker | ALLOWED | ALLOWED | PASS |
| bot-b gets bot-a secret from broker | DENIED | DENIED | PASS |
| bot-a HTTPS to example.com (allowlist) | ALLOWED | ALLOWED | PASS |
| bot-a HTTPS to example.org (blocked) | BLOCKED | BLOCKED | PASS |
| nftables blocks direct (no proxy) | BLOCKED | BLOCKED | PASS |
| audit and proxy logs record events | recorded | recorded | PASS |
| status shows serve and nft table | running | running | PASS |
| stop removes serve and nft table | stopped | stopped | PASS |

**14 passed, 0 failed. OVERALL: PASS.**

## Threat model

Assume a bot (or a prompt or tool result that steers one) tries to read another bot's files, steal its secrets, or call a host it is not allowed to use. BotJail is meant to make that fail when the work is launched with `botjail run`, and to leave an audit trail.

It is not meant to stop:

- a process that already has root on the shared computer
- a kernel exploit (this is user and namespace isolation, not a separate VM)
- a bot that can still run unsandboxed as the shared host user
- access to a shared browser profile or login store

## Limits

- **Same kernel.** A kernel bug can still jump between bots.
- **Bots are not forced through the wrapper.** Anything still running as `box` (or root) can skip `botjail run` and see the whole machine.
- **Shared browser profile / login store.** Desktop and browser sessions are not isolated by this prototype.
- **Proxy bypass without nft.** Programs that ignore `HTTP_PROXY` would go direct if the nftables table were not applied. With the table in place those connections are rejected, except DNS.
- **`/etc` is readable** inside the sandbox (needed for TLS certificates and resolver config). `/etc/shadow` stays unreadable because of file permissions.
- **inotify does not see failed `open` calls.** It is useful for "a file in this home was actually touched." Denied broker and proxy requests are logged separately.
- **No CPU or memory cgroup caps** in this prototype, and no separate network namespace (bots share the host net, filtered by uid and the proxy).
- Demo secrets are placeholders generated at setup. Do not put real credentials in `var/secrets.json` unless you accept that anyone with root can read them. That file is gitignored.

## License

MIT. See [LICENSE](LICENSE).
