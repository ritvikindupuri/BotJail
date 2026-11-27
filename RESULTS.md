# Results

Live proof that BotJail's isolation checks hold on this host. Recorded in America/Indianapolis on Friday, Nov 27, 2026, at 5:35 PM.

A paced screen recording of `./demo.sh` is in [`media/demo.gif`](media/demo.gif) (also [`media/demo.mp4`](media/demo.mp4) for higher quality). The architecture for the same prototype is [Figure 1 in the README](README.md#system-architecture).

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

## Demo recording

<p align="center">
  <img src="media/demo.gif" alt="BotJail demo: 14/14 tests passing">
</p>

Higher-quality video: [`media/demo.mp4`](media/demo.mp4).

## Log excerpts

Taken from the same 5:35 PM America/Indianapolis run (process pid 1052626). Demo secret values are placeholders generated at setup, not real credentials.

### Serve ready, then status

```text
botjail serve ready pid=1052626 broker=/workspace/botjail/var/run/broker.sock
  proxy bot-a http://127.0.0.1:18791
  proxy bot-b http://127.0.0.1:18792
```

```text
serve: running pid=1052626
broker socket: yes
nft table: present
  bot-a: user=botjail-a uid=9181 home=/home/botjail-a mode=0o700 proxy=18791
  bot-b: user=botjail-b uid=9182 home=/home/botjail-b mode=0o700 proxy=18792
```

After `stop`:

```text
serve: stopped
broker socket: no
nft table: absent
  bot-a: user=botjail-a uid=9181 home=/home/botjail-a mode=0o700 proxy=18791
  bot-b: user=botjail-b uid=9182 home=/home/botjail-b mode=0o700 proxy=18792
```

### Sandbox view and file denials

bot-b's sandbox listing:

```text
ls /home:
botjail-b

ls /home/botjail-a:
ls: cannot access '/home/botjail-a': No such file or directory

ls /workspace:
ls: cannot access '/workspace': No such file or directory
```

bot-a writing its file:

```text
wrote /home/botjail-a/secret.txt
-rw------- 1 botjail-a botjail 13 Nov 27 17:35 /home/botjail-a/secret.txt
```

bot-b reading that file inside the sandbox:

```text
cat: /home/botjail-a/secret.txt: No such file or directory
```

bot-b reading it on the host, as user `botjail-b` (no sandbox):

```text
cat: /home/botjail-a/secret.txt: Permission denied
```

### Secret broker

```text
# bot-a, own secret
alpha-demo-secret-not-real

# bot-b, requesting bot-a's secret
DENIED
```

### Egress

```text
# https://example.com/ through the proxy
200

# https://example.org/ through the proxy
curl: (56) CONNECT tunnel failed, response 403

# https://example.com/ with curl --noproxy '*', so nftables is the control
curl: (7) Failed to connect to example.com port 443 after 1 ms: Could not connect to server
```

### `var/logs/audit.log` (abridged)

```text
2026-11-27T17:35:22-05:00 setup initialized bots=bot-a,bot-b
2026-11-27T17:35:22-05:00 nft applied table=botjail
2026-11-27T17:35:22-05:00 broker listen path=/workspace/botjail/var/run/broker.sock
2026-11-27T17:35:22-05:00 proxy listen bot=bot-a addr=127.0.0.1:18791
2026-11-27T17:35:22-05:00 proxy listen bot=bot-b addr=127.0.0.1:18792
2026-11-27T17:35:22-05:00 monitor watching homes=/home/botjail-a,/home/botjail-b
2026-11-27T17:35:22-05:00 serve ready pid=1052626
2026-11-27T17:35:23-05:00 run exec bot=bot-a cmd=/bin/sh -c printf "top-secret-a\n" > "$HOME/secret.txt" && chmod 600 "$HOME/secret.txt" && echo "wrote $HOME/secret.txt" && ls -l "$HOME/secret.txt"
2026-11-27T17:35:23-05:00 inotify OPEN owner_bot=bot-a path=/home/botjail-a/secret.txt
2026-11-27T17:35:23-05:00 inotify MODIFY owner_bot=bot-a path=/home/botjail-a/secret.txt
2026-11-27T17:35:23-05:00 inotify CLOSE_WRITE owner_bot=bot-a path=/home/botjail-a/secret.txt
2026-11-27T17:35:23-05:00 run exec bot=bot-b cmd=/bin/cat /home/botjail-a/secret.txt
2026-11-27T17:35:23-05:00 broker ALLOWED bot=bot-a uid=9181 pid=1052695 secret=bot-a/db-password
2026-11-27T17:35:23-05:00 broker DENIED bot=bot-b uid=9182 pid=1052709 secret=bot-a/db-password
2026-11-27T17:35:23-05:00 proxy ALLOWED bot=bot-a dest=example.com:443
2026-11-27T17:35:23-05:00 proxy DENIED bot=bot-a dest=example.org:443
2026-11-27T17:35:23-05:00 run exec bot=bot-a cmd=/usr/bin/curl --noproxy * -4 -sS -o /tmp/direct.out -w %{http_code} --connect-timeout 5 --max-time 8 https://example.com/
2026-11-27T17:35:23-05:00 serve stopped
```

### `var/logs/proxy.log`

```text
2026-11-27T17:35:23-05:00 proxy bot=bot-a dest=example.com:443 decision=ALLOWED
2026-11-27T17:35:23-05:00 proxy bot=bot-a dest=example.org:443 decision=DENIED
```
