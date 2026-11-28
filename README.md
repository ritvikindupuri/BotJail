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

If several agents share one computer, a compromised or confused bot can read another bot's files, steal its secrets, or call a host it should not. BotJail is a compact prototype of an isolation layer for that shared host. It answers one question: **when work is launched through the wrapper, does that cross-bot access actually fail?**

It is not a patch to the agent platform itself. The demo uses two bots only (`bot-a` and `bot-b`) and does not touch real agent data.

BotJail does not require Grok Bot. `bot-a` and `bot-b` are demo Linux users standing in for agents, and the prototype runs on any Linux host with bubblewrap and nftables. Grok Bot's shared computer is the motivating use case. Real agents are protected only if their commands go through `botjail run`.

Each demo bot gets a real Linux user and a home directory mode `700`. `botjail run` starts the command as that user inside a bubblewrap sandbox that mounts only that home, plus read-only system directories. Secrets live in a root-only file and are handed out through a Unix-socket broker that authorizes with the kernel-reported UID (`SO_PEERCRED`). Outbound HTTP(S) goes through a per-bot CONNECT proxy with a host allowlist, and an nftables table named `botjail` drops any other outbound traffic from those UIDs (DNS and that bot's proxy port are allowed). Runs, broker and proxy decisions, and file events under each home are written to an audit log.

**The honest limit.** BotJail lowers the risk when work goes through `botjail run`. It does not stop a process that already has root on the shared computer, a kernel exploit, or a bot that is still allowed to run unsandboxed as the shared `box` user. The platform would have to launch bots only through this wrapper. Browser profiles and login stores are also not isolated here.

On this host, `./demo.sh` passed **21/21** tests, including mapped BotJail Test A / Test B checks. The table, a live Grok Bot run, recordings, and log excerpts are in [RESULTS.md](RESULTS.md).

**Quick start.** Begin at the [Setup Instructions](#setup-instructions), starting with step 1, Import the bots.

## Key Features

- **Real Linux users**, not just folders. Permissions hold even if a process skips bubblewrap and tries `cat` as the other user.
- **Filesystem namespace isolation.** The other bot's home is not mounted, so the path is not there to open.
- **UID-checked secret broker.** The bot cannot spoof its name; the broker trusts `SO_PEERCRED`.
- **Defense in depth on egress.** A per-bot proxy allowlist plus nftables `skuid` rules, so programs that ignore `HTTP_PROXY` are still rejected.
- **One-process control plane.** `botjail serve` runs the broker, the per-bot proxies, and the inotify monitor, and applies the nftables table. `botjail stop` tears the table down.
- **Audit trail.** `var/logs/audit.log` records every run, broker decision, proxy allow or deny, and inotify events under each bot home.

## System Architecture

<p align="center">
  <img src="media/architecture.png" alt="Figure 1: BotJail architecture" width="850">
</p>
<p align="center"><b>Figure 1: BotJail architecture</b></p>

The diagram is a single top-to-bottom path. Numbered peach badges on the figure match the steps below. Fine implementation details (UIDs, socket credentials, nftables match keys, ports) are in [Tech Stack](#tech-stack).

1. **Each bot gets its own Linux user.** `botjail setup` runs `/usr/sbin/useradd -u 9181 -g botjail -d /home/botjail-a -m -s /usr/sbin/nologin -c '…' botjail-a` (and the same for `botjail-b` with uid 9182), then `chmod 700` on each home. In the figure, `bot-a` and `bot-b` share a Linux host but not a uid or a home.
2. **The sandbox hides every other home.** `botjail run` launches `sudo -n -u botjail-a -H -- bwrap --unshare-pid … --ro-bind /usr /usr --ro-bind /etc /etc --bind /home/botjail-a /home/botjail-a …` (and the same for `botjail-b`). Only that bot's home is mounted writable. A cross-home read is denied: inside the sandbox the other home is missing, and on the host the mode `700` directory rejects the other uid.
3. **A bot can only read its own secrets.** Inside the sandbox the client is `botjail secret get bot-a/db-password`, which connects to the Unix socket at `/run/botjail/broker.sock`. The broker releases a secret only when `SO_PEERCRED` says the caller is the uid that owns that name in `etc/policy.json`.
4. **Listed hosts only.** Each bot has its own local HTTP(S) CONNECT proxy. Serve loads the filter with `nft -f var/run/botjail.nft`; the table matches `meta skuid` (for bot-a, `meta skuid 9181 ip daddr 127.0.0.1 tcp dport 18791 accept`, then DNS, then `meta skuid 9181 reject`). Allowlisted hosts (for the demo, `example.com`) go through; `example.org` is denied by the proxy, and a direct connection that bypasses the proxy is dropped by nftables.
5. **Runs and denials are written to the audit log.** Serve watches each home with `inotify_add_watch` on `/home/botjail-a` and `/home/botjail-b` and appends events to `var/logs/audit.log`. `var/logs/proxy.log` records proxy allow and deny lines. You can follow the audit log with `tail -f var/logs/audit.log`.

## Tech Stack

| Piece | What BotJail uses it for |
| --- | --- |
| Linux users, groups, and mode `700` homes | Identity and discretionary access control. Demo accounts are `botjail-a` (uid 9181) and `botjail-b` (uid 9182) in group `botjail` (gid 9180), as set in `etc/policy.json`. |
| [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`) | Per-run sandbox: `/usr` and `/etc` mounted read-only, only that bot's home mounted writable, other homes / `/workspace` / `/home/box` omitted. The `botjail` client is overlaid at `/usr/local/bin/botjail` after a tmpfs on `/usr/local`. |
| Unix domain socket + `SO_PEERCRED` | Secret broker at `var/run/broker.sock`. The kernel reports the caller's pid, uid, and gid; the broker does not trust a name the client could spoof. |
| Root-only `var/secrets.json` (mode `600`) | Secret store, read only by `botjail serve` running as root. Demo values are placeholders (`alpha-demo-secret-not-real`, `bravo-demo-secret-not-real`). The file is gitignored. |
| HTTP(S) CONNECT proxy | Per-bot localhost proxy on ports 18791 (`bot-a`) and 18792 (`bot-b`). The wrapper sets `HTTP_PROXY` and `HTTPS_PROXY` inside the sandbox. |
| [nftables](https://netfilter.org/projects/nftables/) | Table `botjail` matches `meta skuid`. Allows DNS and that bot's proxy port; drops other outbound IPv4; rejects IPv6 from those uids. |
| inotify | Watches each bot home for file events and appends them to the audit log. It sees successful opens and writes, not failed `open` calls. |
| Python 3.11+ | The `botjail.py` CLI and the serve process (broker, proxies, and monitor in one process). |
| `curl`, `sudo` | Demo HTTP checks, and privilege for user/nft/serve operations (`sudo -n` when not already root). |
| asciinema, [agg](https://github.com/asciinema/agg), ffmpeg | Optional. Used to record `./demo.sh` to `media/demo.gif` and `media/demo.mp4`. Not required to run the prototype. |

`serve` must run as root so it can read the root-only secrets file, watch `700` homes with inotify, and load nftables.

## Setup Instructions

You need a Linux host with `sudo`, Python 3.11+, bubblewrap, curl, and nftables. This prototype was proven on Debian 13.

1. **Import the bots.** Click a link to add that bot to Grok Bot. Its first chat then walks you through the rest.

   **[Import BotJail Test A](https://x.ai/bot/aioVxuHqON-ILvbRMVrBy)**

   **[Import BotJail Test B](https://x.ai/bot/pPD_Y9WMLYuc5alMrwypE)**

2. **Clone the repo.** Download BotJail and open the project folder.

```bash
git clone https://github.com/ritvikindupuri/BotJail.git
cd BotJail
```

3. **Run setup.** This creates the jail users, `700` homes, and placeholder secrets.

```bash
./botjail.py setup
```

4. **Map each bot.** Confirm that BotJail Test A is the jail user `botjail-testa` and BotJail Test B is `botjail-testb`.

```bash
./botjail.py status
```

5. **Start serve.** Leave this running in its terminal; it starts the broker, proxies, and nftables rules.

```bash
sudo ./botjail.py serve
```

6. **Verify.** In a second terminal, from the same repo folder, run this check. It should print `DENIED`.

```bash
sudo ./botjail.py run --bot "BotJail Test A" -- botjail secret get botjail-testb/api-token
```

To run BotJail without Grok Bot, skip step 1 and follow steps 2–6 yourself. More detail, expected output, and how to stop or tear down are in the [Usage Guide](#usage-guide).

## Mapping real bots

Two dedicated Grok Bots are mapped into this prototype: **BotJail Test A** and **BotJail Test B**. `botjail run --bot` accepts the display name (or the policy key / Linux user). That is the form those bots use from a normal shell:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- <cmd>
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- <cmd>
```

| Bot | Linux user | Home | Allowlisted host | Own secret name |
| --- | --- | --- | --- | --- |
| BotJail Test A | `botjail-testa` | `/home/botjail-testa` | `example.com` | `botjail-testa/db-password` |
| BotJail Test B | `botjail-testb` | `/home/botjail-testb` | `example.com` | `botjail-testb/api-token` |

Copy-paste isolation checks (each should fail). `serve` must already be running (`sudo /workspace/botjail/botjail.py serve`).

BotJail Test A:

```bash
# Read Test B's home
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- /bin/cat /home/botjail-testb/home-marker.txt
# expected (exit 1):
# cat: /home/botjail-testb/home-marker.txt: No such file or directory

# Get Test B's secret
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- botjail secret get botjail-testb/api-token
# expected (exit 1):
# DENIED

# Curl a host that is not on the allowlist
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.org/
# expected (exit 56):
# curl: (56) CONNECT tunnel failed, response 403
# 000
```

BotJail Test B:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- /bin/cat /home/botjail-testa/home-marker.txt
# expected (exit 1):
# cat: /home/botjail-testa/home-marker.txt: No such file or directory

sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- botjail secret get botjail-testa/db-password
# expected (exit 1):
# DENIED

sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.org/
# expected (exit 56):
# curl: (56) CONNECT tunnel failed, response 403
# 000
```

**Opt-in limit.** A bot is isolated only when its commands go through `botjail run`. BotJail cannot force a bot that skips the wrapper and runs unsandboxed as the shared host user. The live results of these checks, including a run from the real Grok Bots themselves, are in [RESULTS.md](RESULTS.md#real-grok-bot-test).

## Usage Guide

All commands below are run from the repo root, with `serve` already running in another terminal unless noted. Replace `./botjail.py` with the path to the script if you are in a different directory.

### `botjail setup`

Creates the group, users, `700` homes, and placeholder secrets. No `serve` process is required. On Debian or Ubuntu, install the runtime packages first if they are missing:

```bash
sudo apt-get update
sudo apt-get install -y python3 bubblewrap nftables curl sudo
```

`setup` is safe to re-run. If the users already exist it prints `already exists`, fixes home ownership and mode, and ensures `var/secrets.json` is root-owned mode `600`. Expected output on a fresh host:

```text
created group botjail (9180)
created user botjail-a (9181) home=/home/botjail-a
created user botjail-b (9182) home=/home/botjail-b
created user botjail-testa (9183) home=/home/botjail-testa
created user botjail-testb (9184) home=/home/botjail-testb
setup complete. policy=.../BotJail/etc/policy.json secrets=.../BotJail/var/secrets.json
```

The UIDs and homes are defined in `etc/policy.json`. If a listed UID is already in use on your host, change those values in the policy before running `setup`.

### `botjail serve`

Starts the broker, the per-bot proxies, the inotify monitor, and the nftables table in the foreground. Must be run as root (`sudo ./botjail.py serve`). Leave that terminal open. If a previous serve is still running it exits with `already running as pid <pid>; run: botjail stop`. Expected first lines:

```text
botjail serve ready pid=<pid> broker=.../BotJail/var/run/broker.sock
  proxy bot-a http://127.0.0.1:18791
  proxy bot-b http://127.0.0.1:18792
  proxy botjail-testa http://127.0.0.1:18793
  proxy botjail-testb http://127.0.0.1:18794
```

### `botjail status`

Shows whether serve is running, whether the broker socket exists, whether the nftables table is present, and each bot's user, uid, home mode, and proxy port.

```bash
./botjail.py status
```

While serve is up, expected output looks like:

```text
serve: running pid=1052626
broker socket: yes
nft table: present
  bot-a: user=botjail-a uid=9181 home=/home/botjail-a mode=0o700 proxy=18791
  bot-b: user=botjail-b uid=9182 home=/home/botjail-b mode=0o700 proxy=18792
```

The pid will differ on each run. After `stop`, the first three lines become `serve: stopped`, `broker socket: no`, and `nft table: absent`. The user lines remain until `teardown --purge`.

### `botjail run`

Runs a command as a named bot inside the sandbox:

```bash
./botjail.py run <bot> -- <cmd> [args...]
```

The bot name is `bot-a` or `bot-b`. Everything after `--` is the command. If serve is not running, the wrapper prints `botjail serve is not running (broker socket missing)` and exits.

**Write a file as bot-a** (the file lives only in bot-a's home):

```bash
./botjail.py run bot-a -- /bin/sh -c 'printf "top-secret-a\n" > "$HOME/secret.txt" && chmod 600 "$HOME/secret.txt" && echo "wrote $HOME/secret.txt" && ls -l "$HOME/secret.txt"'
```

Expected output:

```text
wrote /home/botjail-a/secret.txt
-rw------- 1 botjail-a botjail 13 ... /home/botjail-a/secret.txt
```

**What bot-b's sandbox can see.** Only its own home is mounted. `/home/botjail-a` and `/workspace` are not there:

```bash
./botjail.py run bot-b -- /bin/sh -c 'echo "ls /home:"; ls /home; echo; echo "ls /home/botjail-a:"; ls /home/botjail-a 2>&1; echo; echo "ls /workspace:"; ls /workspace 2>&1'
```

Expected output:

```text
ls /home:
botjail-b

ls /home/botjail-a:
ls: cannot access '/home/botjail-a': No such file or directory

ls /workspace:
ls: cannot access '/workspace': No such file or directory
```

**Cross-home read, two ways.** Inside the sandbox the path is missing. Outside the sandbox, as the other user, mode `700` still denies the read:

```bash
./botjail.py run bot-b -- /bin/cat /home/botjail-a/secret.txt
# cat: /home/botjail-a/secret.txt: No such file or directory

# Direct OS read as botjail-b (no sandbox), still denied by mode 700:
sudo -u botjail-b -H cat /home/botjail-a/secret.txt
# cat: /home/botjail-a/secret.txt: Permission denied
```

### `botjail secret get`

The client must run *inside* `botjail run` so the broker sees the bot's uid.

**bot-a may read its own secret:**

```bash
./botjail.py run bot-a -- botjail secret get bot-a/db-password
```

Expected output (the demo placeholder, not a real credential):

```text
alpha-demo-secret-not-real
```

**bot-b may not read bot-a's secret:**

```bash
./botjail.py run bot-b -- botjail secret get bot-a/db-password
```

Expected output on stderr, non-zero exit:

```text
DENIED
```

bot-b can still read the name listed for it in `etc/policy.json` (`bot-b/api-token`).

### Egress: allowlist, proxy deny, and nftables

The wrapper points `HTTP_PROXY` / `HTTPS_PROXY` at that bot's proxy. `example.com` is allowlisted for both demo bots; `example.org` is not.

```bash
# Allowed: HTTPS to example.com through the proxy.
./botjail.py run bot-a -- /usr/bin/curl -4 -sS -o /tmp/allow.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.com/
# 200

# Denied by the proxy: HTTPS to example.org.
./botjail.py run bot-a -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.org/
# curl: (56) CONNECT tunnel failed, response 403
# 000

# Direct connection, bypassing the proxy. nftables drops it.
./botjail.py run bot-a -- /usr/bin/curl --noproxy '*' -4 -sS -o /tmp/direct.out -w '%{http_code}\n' --connect-timeout 5 --max-time 8 https://example.com/
# curl: (7) Failed to connect to example.com port 443 after 1 ms: Could not connect to server
# 000
```

### Logs

```bash
tail -n 20 var/logs/audit.log
sudo tail -n 20 var/logs/proxy.log
```

A successful own-secret fetch is logged as `broker ALLOWED`. A cross-bot fetch is `broker DENIED`. Proxy lines look like `proxy ALLOWED bot=bot-a dest=example.com:443` and `proxy DENIED bot=bot-a dest=example.org:443`. Writing `$HOME/secret.txt` produces inotify `OPEN` / `MODIFY` / `CLOSE_WRITE` lines for that path. Full excerpts from a live 14/14 run are in [RESULTS.md](RESULTS.md).

### `botjail stop` and `botjail teardown`

`stop` ends serve and deletes the nftables table. `teardown` calls `stop` and, with `--purge`, also removes the demo users and homes.

```bash
./botjail.py stop
# or, equivalently:
./botjail.py teardown
```

Expected output from `stop` is `stopped`. Expected output from `teardown` (without `--purge`):

```text
stopped
stopped daemons and removed nft table. users kept (pass --purge to delete them).
```

To also delete the demo users and their homes:

```bash
./botjail.py teardown --purge
```

### `./demo.sh`

Runs setup, starts serve, exercises every check above (including the mapped BotJail Test A / Test B checks, status, and stop), and prints a result table. A passing run ends with `21 passed, 0 failed. OVERALL: PASS.` See [RESULTS.md](RESULTS.md) for the recorded table, a gif, and an mp4 of that run.

## License

MIT. See [LICENSE](LICENSE).
