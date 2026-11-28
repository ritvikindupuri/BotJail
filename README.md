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

If several agents share one computer, a compromised or confused bot can read another bot's files, steal its secrets, or call a host it should not. BotJail is a prototype isolation layer that gives each bot its own Linux user and sandbox, so a command launched through `botjail run` cannot reach another bot's files, secrets, or blocked hosts. On this host, `./demo.sh` passed **21/21** tests, including a live run of BotJail Test A and BotJail Test B; the table, recordings, and log excerpts are in [RESULTS.md](RESULTS.md).

**The honest limit.** BotJail only protects work that goes through `botjail run`. It does not stop root, a kernel exploit, or a bot still allowed to run unsandboxed, and it does not isolate browser profiles or login stores.

**Quick start.** Begin at the [Setup Instructions](#setup-instructions), starting with step 1, Import the bots.

**Documentation.** The full technical write-up (design, components, request flow, results, and limits) is in [docs/BotJail_Technical_Documentation.pdf](docs/BotJail_Technical_Documentation.pdf).

## Key Features

- **Real Linux users**, not just folders. Permissions hold even if a process skips bubblewrap.
- **Filesystem namespace isolation.** The other bot's home is not mounted, so the path is not there to open.
- **UID-checked secret broker.** The bot cannot spoof its name; the broker trusts `SO_PEERCRED`.
- **Defense in depth on egress.** A per-bot HTTP(S) CONNECT proxy allowlist plus nftables `skuid` rules, so programs that ignore `HTTP_PROXY` are still rejected.
- **One-process control plane.** `botjail serve` runs the broker, proxies, and inotify monitor, and applies the nftables table.
- **Audit trail.** `var/logs/audit.log` records runs, broker and proxy decisions, and file events under each bot home.

## System Architecture

<p align="center">
  <img src="media/architecture.png" alt="Figure 1: BotJail architecture" width="850">
</p>
<p align="center"><b>Figure 1: BotJail architecture</b></p>

The diagram is a single top-to-bottom path. Numbered peach badges match the steps below. Implementation details are in [Tech Stack](#tech-stack).

1. **Each bot gets its own Linux user.** `botjail setup` creates the account with `useradd` and `chmod 700` on its home. `bot-a` and `bot-b` share a host but not a uid or a home.
2. **The sandbox hides every other home.** `botjail run` starts the command as that user inside bubblewrap, with only that home mounted writable. Inside the sandbox the other home is missing; on the host, mode `700` rejects the other uid.
3. **A bot can only read its own secrets.** The client calls `botjail secret get`. The broker releases a secret only when `SO_PEERCRED` says the caller is the uid that owns that name in `etc/policy.json`.
4. **Listed hosts only.** Each bot has a local HTTP(S) CONNECT proxy. Serve loads `nft -f var/run/botjail.nft`, matching `meta skuid`. Allowlisted hosts such as `example.com` go through; `example.org` is denied by the proxy, and a direct bypass is dropped by nftables.
5. **Runs and denials are written to the audit log.** Serve watches each home with inotify and appends events to `var/logs/audit.log` (`tail -f var/logs/audit.log`).

## Tech Stack

| Piece | What BotJail uses it for |
| --- | --- |
| Linux users and mode `700` homes | Identity and access control. Demo users `botjail-a` (9181) and `botjail-b` (9182) are set in `etc/policy.json`. |
| [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`) | Per-run sandbox: `/usr` and `/etc` read-only, only that bot's home writable. |
| Unix socket + `SO_PEERCRED` | Secret broker at `var/run/broker.sock`. The kernel reports the caller's uid, which the client cannot spoof. |
| Root-only `var/secrets.json` (mode `600`) | Secret store, read only by `botjail serve`. Demo values are placeholders. Gitignored. |
| HTTP(S) CONNECT proxy | Per-bot localhost proxy (18791 / 18792). The wrapper sets `HTTP_PROXY` and `HTTPS_PROXY`. |
| [nftables](https://netfilter.org/projects/nftables/) | Table `botjail` matches `meta skuid`. Allows DNS and the bot's proxy port; drops other outbound traffic. |
| inotify | Watches each bot home and appends file events to the audit log. |
| Python 3.11+ | The `botjail.py` CLI and the serve process. |
| `curl`, `sudo` | Demo HTTP checks, and privilege for user, nft, and serve operations. |
| asciinema, [agg](https://github.com/asciinema/agg), ffmpeg | Optional. Used to record `./demo.sh`. Not required to run the prototype. |

`serve` must run as root to read secrets, watch `700` homes, and load nftables.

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

**BotJail Test A** and **BotJail Test B** are mapped to the jail users `botjail-testa` and `botjail-testb`. `botjail run --bot` accepts the display name (or the policy key / Linux user):

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- <cmd>
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- <cmd>
```

A bot is isolated only when its commands go through `botjail run`. Live isolation results, including a run from the real Grok Bots, are in [RESULTS.md](RESULTS.md#real-grok-bot-test).

## Usage Guide

Run these from the repo root, with `serve` already running in another terminal unless noted.

### `botjail setup`

Creates the group, users, `700` homes, and placeholder secrets.

<details>
<summary>Install packages, expected output, and UID notes</summary>

On Debian or Ubuntu, install the runtime packages first if they are missing:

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

</details>

### `botjail serve`

Starts the broker, proxies, inotify monitor, and nftables table in the foreground. Run as root and leave the terminal open.

<details>
<summary>Expected output and already-running error</summary>

If a previous serve is still running it exits with `already running as pid <pid>; run: botjail stop`. Expected first lines:

```text
botjail serve ready pid=<pid> broker=.../BotJail/var/run/broker.sock
  proxy bot-a http://127.0.0.1:18791
  proxy bot-b http://127.0.0.1:18792
  proxy botjail-testa http://127.0.0.1:18793
  proxy botjail-testb http://127.0.0.1:18794
```

</details>

### `botjail status`

Shows whether serve is running and lists each bot's user, home, and proxy port.

<details>
<summary>Command and expected output</summary>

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
  botjail-testa: user=botjail-testa uid=9183 home=/home/botjail-testa mode=0o700 proxy=18793
  botjail-testb: user=botjail-testb uid=9184 home=/home/botjail-testb mode=0o700 proxy=18794
```

The pid will differ on each run. After `stop`, the first three lines become `serve: stopped`, `broker socket: no`, and `nft table: absent`. The user lines remain until `teardown --purge`.

</details>

### `botjail run`

Runs a command as a named bot inside the sandbox: `./botjail.py run <bot> -- <cmd>`.

<details>
<summary>Examples: write a file, list homes, and cross-home reads</summary>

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

</details>

### `botjail secret get`

Must run *inside* `botjail run` so the broker sees the bot's uid.

<details>
<summary>Allowed and denied secret fetches</summary>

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

</details>

### Egress: allowlist, proxy deny, and nftables

`example.com` is allowlisted; `example.org` is not. nftables drops direct connections that bypass the proxy.

<details>
<summary>Allowed, proxy-denied, and nftables-dropped requests</summary>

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

</details>

### Logs

Runs, broker decisions, and file events go to `var/logs/audit.log`; proxy allow and deny lines go to `var/logs/proxy.log`.

<details>
<summary>How to tail the logs and what the lines look like</summary>

```bash
tail -n 20 var/logs/audit.log
sudo tail -n 20 var/logs/proxy.log
```

A successful own-secret fetch is logged as `broker ALLOWED`. A cross-bot fetch is `broker DENIED`. Proxy lines look like `proxy ALLOWED bot=bot-a dest=example.com:443` and `proxy DENIED bot=bot-a dest=example.org:443`. Writing `$HOME/secret.txt` produces inotify `OPEN` / `MODIFY` / `CLOSE_WRITE` lines for that path. Full excerpts from a live 21/21 run are in [RESULTS.md](RESULTS.md).

</details>

### `botjail stop` and `botjail teardown`

`stop` ends serve and removes the nftables table. `teardown --purge` also deletes the demo users and homes.

<details>
<summary>Commands and expected output</summary>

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

</details>

### `./demo.sh`

Runs the full isolation suite and prints a result table. A pass is `21 passed, 0 failed`.

<details>
<summary>How to run it and what a pass looks like</summary>

```bash
./demo.sh
```

A passing run ends with `21 passed, 0 failed. OVERALL: PASS.` See [RESULTS.md](RESULTS.md) for the recorded table, a gif, and an mp4 of that run.

</details>

## License

MIT. See [LICENSE](LICENSE).
