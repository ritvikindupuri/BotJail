# Results

Live proof that BotJail's isolation checks hold on this host. The `./demo.sh` recording below was captured in America/Indianapolis on Saturday, Nov 28, 2026, at 10:32 AM. The real Grok Bot run in the section that follows was completed the same morning.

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
| Test A/B write home markers | write OK | write OK | PASS |
| Test A reads Test B home | DENIED | DENIED | PASS |
| Test B reads Test A home | DENIED | DENIED | PASS |
| Test A gets Test B secret | DENIED | DENIED | PASS |
| Test B gets Test A secret | DENIED | DENIED | PASS |
| Test A HTTPS example.org blocked | BLOCKED | BLOCKED | PASS |
| Test B HTTPS example.org blocked | BLOCKED | BLOCKED | PASS |
| status shows serve and nft table | running | running | PASS |
| stop removes serve and nft table | stopped | stopped | PASS |

**21 passed, 0 failed. OVERALL: PASS.**

## Real Grok Bot test

BotJail Test A and BotJail Test B each ran the isolation commands from their own shells, through `sudo /workspace/botjail/botjail.py run --bot "<name>" -- …`. Both got the expected denials.

### BotJail Test A

Read BotJail Test B's home:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- /bin/cat /home/botjail-testb/home-marker.txt
```

```text
cat: /home/botjail-testb/home-marker.txt: No such file or directory
```

Exit 1.

Get BotJail Test B's secret:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- botjail secret get botjail-testb/api-token
```

```text
DENIED
```

Exit 1.

Curl a host that is not on the allowlist:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test A" -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.org/
```

```text
curl: (56) CONNECT tunnel failed, response 403
000
```

Exit 56.

### BotJail Test B

Read BotJail Test A's home:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- /bin/cat /home/botjail-testa/home-marker.txt
```

```text
cat: /home/botjail-testa/home-marker.txt: No such file or directory
```

Exit 1.

Get BotJail Test A's secret:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- botjail secret get botjail-testa/db-password
```

```text
DENIED
```

Exit 1.

Curl a host that is not on the allowlist:

```bash
sudo /workspace/botjail/botjail.py run --bot "BotJail Test B" -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w '%{http_code}\n' --connect-timeout 8 --max-time 12 https://example.org/
```

```text
curl: (56) CONNECT tunnel failed, response 403
000
```

Exit 56.

## Demo recording

<p align="center">
  <img src="media/demo.gif" alt="BotJail demo: 21/21 tests passing">
</p>

Higher-quality video: [`media/demo.mp4`](media/demo.mp4).

## Log excerpts

Taken from the same 10:32 AM America/Indianapolis `./demo.sh` run. Demo secret values are placeholders generated at setup, not real credentials.

### Serve ready, then status

```text
botjail serve ready pid=1158906 broker=/workspace/botjail/var/run/broker.sock
  proxy bot-a http://127.0.0.1:18791
  proxy bot-b http://127.0.0.1:18792
  proxy botjail-testa http://127.0.0.1:18793
  proxy botjail-testb http://127.0.0.1:18794
```

```text
serve: running pid=1158906
broker socket: yes
nft table: present
  bot-a: user=botjail-a uid=9181 home=/home/botjail-a mode=0o700 proxy=18791
  bot-b: user=botjail-b uid=9182 home=/home/botjail-b mode=0o700 proxy=18792
  botjail-testa (BotJail Test A): user=botjail-testa uid=9183 home=/home/botjail-testa mode=0o700 proxy=18793
  botjail-testb (BotJail Test B): user=botjail-testb uid=9184 home=/home/botjail-testb mode=0o700 proxy=18794
```

After `stop`:

```text
serve: stopped
broker socket: no
nft table: absent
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
-rw------- 1 botjail-a botjail 13 Nov 28 10:32 /home/botjail-a/secret.txt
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

### Mapped BotJail Test A / Test B

```text
# Test A reads Test B's home
cat: /home/botjail-testb/home-marker.txt: No such file or directory

# Test B reads Test A's home
cat: /home/botjail-testa/home-marker.txt: No such file or directory

# Test A gets Test B's secret
DENIED

# Test B gets Test A's secret
DENIED

# Test A or Test B: curl https://example.org/
curl: (56) CONNECT tunnel failed, response 403
```

### `var/logs/audit.log` (abridged)

```text
2026-11-28T10:32:47-05:00 broker listen path=/workspace/botjail/var/run/broker.sock
2026-11-28T10:32:47-05:00 proxy listen bot=bot-a addr=127.0.0.1:18791
2026-11-28T10:32:47-05:00 proxy listen bot=bot-b addr=127.0.0.1:18792
2026-11-28T10:32:47-05:00 proxy listen bot=botjail-testa addr=127.0.0.1:18793
2026-11-28T10:32:47-05:00 proxy listen bot=botjail-testb addr=127.0.0.1:18794
2026-11-28T10:32:47-05:00 broker ALLOWED bot=bot-a uid=9181 pid=1158970 secret=bot-a/db-password
2026-11-28T10:32:47-05:00 broker DENIED bot=bot-b uid=9182 pid=1158979 secret=bot-a/db-password
2026-11-28T10:32:48-05:00 proxy ALLOWED bot=bot-a dest=example.com:443
2026-11-28T10:32:48-05:00 proxy DENIED bot=bot-a dest=example.org:443
```

### `var/logs/proxy.log`

```text
2026-11-28T10:32:48-05:00 proxy bot=bot-a dest=example.com:443 decision=ALLOWED
2026-11-28T10:32:48-05:00 proxy bot=bot-a dest=example.org:443 decision=DENIED
```
