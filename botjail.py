#!/usr/bin/env python3
"""BotJail: per-bot isolation layer (prototype).

Gives each demo bot its own Linux user and home, runs commands inside
bubblewrap so only that home is visible, hands out secrets only through
a UID-checked broker, and lets outbound HTTP(S) through a per-bot
allowlist proxy (enforced again with nftables).
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import json
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ETC = ROOT / "etc"
VAR = ROOT / "var"
RUN = VAR / "run"
LOGS = VAR / "logs"
POLICY_PATH = ETC / "policy.json"
SECRETS_PATH = VAR / "secrets.json"
AUDIT_LOG = LOGS / "audit.log"
PROXY_LOG = LOGS / "proxy.log"
PID_PATH = RUN / "serve.pid"
BROKER_SOCK = RUN / "broker.sock"
NFT_TABLE = "botjail"

SO_PEERCRED = 17
UCRED = struct.Struct("III")  # pid, uid, gid on Linux x86_64

IN_CLOEXEC = 0x80000
IN_NONBLOCK = 0x800
IN_ACCESS = 0x00000001
IN_MODIFY = 0x00000002
IN_ATTRIB = 0x00000004
IN_CLOSE_WRITE = 0x00000008
IN_OPEN = 0x00000020
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_ISDIR = 0x40000000
IN_Q_OVERFLOW = 0x00004000
IN_MASK = (
    IN_ACCESS | IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_OPEN
    | IN_MOVED_TO | IN_CREATE | IN_DELETE
)

DEMO_SECRETS = {
    "bot-a/db-password": "alpha-demo-secret-not-real",
    "bot-b/api-token": "bravo-demo-secret-not-real",
    "botjail-testa/db-password": "testa-demo-secret-not-real",
    "botjail-testb/api-token": "testb-demo-secret-not-real",
}

WRAP_ERR = 125  # wrapper itself failed, not the jailed command


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_policy() -> dict:
    if not POLICY_PATH.exists():
        sys.exit(f"missing policy: {POLICY_PATH}")
    with POLICY_PATH.open() as f:
        return json.load(f)


def resolve_bot(policy: dict, token: str) -> str:
    """Map a bot key, display name, Linux user, or Grok Bot id to the policy key."""
    token = (token or "").strip()
    bots = policy.get("bots") or {}
    if token in bots:
        return token
    lowered = token.lower()
    for name, cfg in bots.items():
        aliases = [
            name,
            cfg.get("user"),
            cfg.get("id"),
            cfg.get("name"),
            cfg.get("display_name"),
        ]
        for alias in aliases:
            if not alias:
                continue
            if alias == token or str(alias).lower() == lowered:
                return name
    known = []
    for name, cfg in bots.items():
        parts = [name]
        if cfg.get("name"):
            parts.append(str(cfg["name"]))
        if cfg.get("id"):
            parts.append(str(cfg["id"]))
        known.append("=".join(parts))
    sys.exit(f"unknown bot: {token!r} (known: {', '.join(known)})")


def bot_cfg(policy: dict, name: str) -> dict:
    key = resolve_bot(policy, name)
    return policy["bots"][key]


def uid_to_bot(policy: dict) -> dict[int, str]:
    return {int(cfg["uid"]): name for name, cfg in policy["bots"].items()}


def audit(component: str, msg: str, **fields) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    parts = " ".join(f"{k}={v}" for k, v in fields.items())
    line = f"{now()} {component} {msg}" + (f" {parts}" if parts else "")
    with AUDIT_LOG.open("a") as f:
        f.write(line + "\n")


def sudo(*args: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    # Already-root callers (botjail serve under sudo) skip the extra hop.
    if os.geteuid() == 0:
        cmd = list(args)
    else:
        cmd = ["sudo", "-n", "--", *args]
    return subprocess.run(cmd, check=check, **kw)


def have_user(name: str) -> bool:
    return subprocess.run(["getent", "passwd", name], stdout=subprocess.DEVNULL).returncode == 0


def have_group(name: str) -> bool:
    return subprocess.run(["getent", "group", name], stdout=subprocess.DEVNULL).returncode == 0


def pid_is_running(pid: int) -> bool:
    # serve often runs as root; os.kill(pid, 0) as an unprivileged user
    # raises PermissionError, which is not "not running".
    if Path(f"/proc/{pid}").exists():
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def cmd_setup(_args: argparse.Namespace) -> int:
    policy = load_policy()
    VAR.mkdir(parents=True, exist_ok=True)
    RUN.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)

    group = policy["group"]
    gid = int(policy["gid"])
    if not have_group(group):
        sudo("/usr/sbin/groupadd", "-g", str(gid), group)
        print(f"created group {group} ({gid})")
    else:
        print(f"group {group} already exists")

    for name, cfg in policy["bots"].items():
        user = cfg["user"]
        uid = int(cfg["uid"])
        home = cfg["home"]
        if not have_user(user):
            sudo(
                "/usr/sbin/useradd",
                "-u", str(uid),
                "-g", group,
                "-d", home,
                "-m",
                "-s", "/usr/sbin/nologin",
                "-c", f"BotJail demo user for {name}; safe to delete",
                user,
            )
            print(f"created user {user} ({uid}) home={home}")
        else:
            print(f"user {user} already exists")
        sudo("chown", "-R", f"{user}:{group}", home)
        sudo("chmod", "700", home)

    if SECRETS_PATH.exists():
        try:
            existing = json.loads(SECRETS_PATH.read_text())
        except PermissionError:
            raw = sudo("cat", str(SECRETS_PATH), check=True, stdout=subprocess.PIPE, text=True)
            existing = json.loads(raw.stdout or "{}")
        if not isinstance(existing, dict):
            existing = {}
        merged = dict(existing)
        added = False
        for key, value in DEMO_SECRETS.items():
            if key not in merged:
                merged[key] = value
                added = True
        if added:
            tmp = VAR / "secrets.json.tmp"
            tmp.write_text(json.dumps(merged, indent=2) + "\n")
            sudo("cp", str(tmp), str(SECRETS_PATH))
            tmp.unlink(missing_ok=True)
    else:
        SECRETS_PATH.write_text(json.dumps(DEMO_SECRETS, indent=2) + "\n")
    sudo("chown", "root:root", str(SECRETS_PATH))
    sudo("chmod", "600", str(SECRETS_PATH))

    audit("setup", "initialized", bots=",".join(policy["bots"]))
    print(f"setup complete. policy={POLICY_PATH} secrets={SECRETS_PATH}")
    return 0


def nft_clear() -> None:
    sudo("nft", "delete", "table", "ip", NFT_TABLE, check=False,
         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sudo("nft", "delete", "table", "ip6", NFT_TABLE, check=False,
         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def nft_apply(policy: dict) -> None:
    nft_clear()
    bind = policy.get("proxy_bind") or "127.0.0.1"
    ip4 = [f"table ip {NFT_TABLE} {{", "  chain output {",
           "    type filter hook output priority 0; policy accept;"]
    ip6 = [f"table ip6 {NFT_TABLE} {{", "  chain output {",
           "    type filter hook output priority 0; policy accept;"]
    for _name, cfg in policy["bots"].items():
        uid = int(cfg["uid"])
        port = int(cfg["proxy_port"])
        ip4.append(f"    meta skuid {uid} ip daddr {bind} tcp dport {port} accept")
        ip4.append(f"    meta skuid {uid} udp dport 53 accept")
        ip4.append(f"    meta skuid {uid} tcp dport 53 accept")
        ip4.append(f"    meta skuid {uid} reject")
        ip6.append(f"    meta skuid {uid} reject")
    ip4 += ["  }", "}"]
    ip6 += ["  }", "}"]
    rules = RUN / "botjail.nft"
    RUN.mkdir(parents=True, exist_ok=True)
    rules.write_text("\n".join(ip4 + ip6) + "\n")
    sudo("nft", "-f", str(rules))
    audit("nft", "applied", table=NFT_TABLE)


def load_secrets() -> dict:
    with open(SECRETS_PATH) as f:
        return json.load(f)


def cmd_teardown(args: argparse.Namespace) -> int:
    cmd_stop(argparse.Namespace())
    if not getattr(args, "purge", False):
        print("stopped daemons and removed nft table. users kept (pass --purge to delete them).")
        return 0
    policy = load_policy()
    for _name, cfg in policy["bots"].items():
        user = cfg["user"]
        home = cfg["home"]
        if have_user(user):
            sudo("/usr/sbin/userdel", "-r", user, check=False)
            if Path(home).exists() and Path(home).is_dir():
                sudo("rm", "-rf", home, check=False)
            print(f"removed user {user}")
    group = policy["group"]
    if have_group(group):
        sudo("/usr/sbin/groupdel", group, check=False)
        print(f"removed group {group}")
    audit("teardown", "purged demo users")
    return 0


def broker_handle(conn: socket.socket, policy: dict, secrets: dict) -> None:
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, UCRED.size)
        pid, uid, _gid = UCRED.unpack(creds)
        by_uid = uid_to_bot(policy)
        bot = by_uid.get(uid)
        conn.settimeout(5)
        raw = b""
        while b"\n" not in raw and len(raw) < 4096:
            chunk = conn.recv(1024)
            if not chunk:
                break
            raw += chunk
        try:
            req = json.loads(raw.decode() or "{}")
        except json.JSONDecodeError:
            conn.sendall(b'{"ok":false,"error":"bad-request"}\n')
            return
        name = str(req.get("name") or "")
        if not bot:
            audit("broker", "DENIED", reason="unknown-uid", uid=uid, pid=pid, secret=name)
            conn.sendall(b'{"ok":false,"error":"DENIED"}\n')
            return
        allowed = set(policy["bots"][bot].get("secrets") or [])
        if req.get("cmd") != "get" or not name:
            conn.sendall(b'{"ok":false,"error":"bad-request"}\n')
            return
        if name not in allowed or name not in secrets:
            audit("broker", "DENIED", bot=bot, uid=uid, pid=pid, secret=name)
            conn.sendall(b'{"ok":false,"error":"DENIED"}\n')
            return
        audit("broker", "ALLOWED", bot=bot, uid=uid, pid=pid, secret=name)
        conn.sendall((json.dumps({"ok": True, "value": secrets[name]}) + "\n").encode())
    except Exception as exc:
        audit("broker", "error", error=repr(exc))
        try:
            conn.sendall(b'{"ok":false,"error":"error"}\n')
        except OSError:
            pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


def start_broker(policy: dict, stop: threading.Event) -> socket.socket:
    if BROKER_SOCK.exists():
        try:
            BROKER_SOCK.unlink()
        except OSError:
            pass
    secrets = load_secrets()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(str(BROKER_SOCK))
    # Demo bots must be able to connect; authorization is SO_PEERCRED, not perms.
    os.chmod(BROKER_SOCK, 0o666)
    sock.listen(16)
    sock.settimeout(0.3)
    audit("broker", "listen", path=str(BROKER_SOCK))

    def loop() -> None:
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if stop.is_set():
                    break
                continue
            threading.Thread(target=broker_handle, args=(conn, policy, secrets), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return sock


def secret_get_client(name: str) -> int:
    path = os.environ.get("BOTJAIL_BROKER") or str(BROKER_SOCK)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(5)
        sock.connect(path)
        sock.sendall((json.dumps({"cmd": "get", "name": name}) + "\n").encode())
        raw = sock.makefile().readline()
        resp = json.loads(raw or "{}")
    except Exception as exc:
        print(f"DENIED: broker error ({exc})", file=sys.stderr)
        return 1
    finally:
        sock.close()
    if not resp.get("ok"):
        print(resp.get("error") or "DENIED", file=sys.stderr)
        return 1
    print(resp["value"])
    return 0


def host_allowed(cfg: dict, host: str) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    if ":" in host and not host.startswith("["):
        host = host.split(":")[0]
    allowed = {h.lower().rstrip(".") for h in (cfg.get("allow_hosts") or [])}
    return host in allowed


def parse_proxy_request(header: bytes) -> tuple[str, str, int] | None:
    try:
        first = header.split(b"\r\n", 1)[0].decode("ascii", "replace")
        method, target, _proto = first.split(" ", 2)
    except ValueError:
        return None
    method = method.upper()
    if method == "CONNECT":
        hostport = target.strip()
        if ":" in hostport:
            host, port_s = hostport.rsplit(":", 1)
            try:
                port = int(port_s)
            except ValueError:
                return None
        else:
            host, port = hostport, 443
        return ("CONNECT", host, port)
    if target.startswith("http://") or target.startswith("https://"):
        rest = target.split("://", 1)[1]
        hostport = rest.split("/", 1)[0]
        default = 443 if target.startswith("https://") else 80
        if ":" in hostport:
            host, port_s = hostport.rsplit(":", 1)
            try:
                port = int(port_s)
            except ValueError:
                return None
        else:
            host, port = hostport, default
        return (method, host, port)
    host = ""
    for line in header.split(b"\r\n")[1:]:
        if line.lower().startswith(b"host:"):
            host = line.split(b":", 1)[1].decode("ascii", "replace").strip()
            break
    if not host:
        return None
    if ":" in host:
        h, p = host.rsplit(":", 1)
        try:
            return (method, h, int(p))
        except ValueError:
            return (method, host, 80)
    return (method, host, 80)


def tunnel(a: socket.socket, b: socket.socket) -> None:
    sockets = [a, b]
    try:
        while True:
            r, _, _ = select.select(sockets, [], [], 30)
            if not r:
                break
            for s in r:
                other = b if s is a else a
                data = s.recv(65536)
                if not data:
                    return
                other.sendall(data)
    except OSError:
        return
    finally:
        for s in (a, b):
            try:
                s.close()
            except OSError:
                pass


def proxy_handle(conn: socket.socket, bot: str, cfg: dict) -> None:
    dest = "-"
    decision = "DENIED"
    try:
        conn.settimeout(10)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        parsed = parse_proxy_request(data)
        if not parsed:
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            dest = "malformed"
            return
        method, host, port = parsed
        dest = f"{host}:{port}"
        if not host_allowed(cfg, host):
            body = b"BotJail: host not on this bot's allowlist\n"
            conn.sendall(
                b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n"
                b"Connection: close\r\nContent-Length: "
                + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            return
        try:
            upstream = socket.create_connection((host, port), timeout=8)
        except OSError as exc:
            body = f"BotJail: upstream connect failed ({exc})\n".encode()
            conn.sendall(
                b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\n"
                b"Connection: close\r\nContent-Length: "
                + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            decision = "UPSTREAM-FAIL"
            return
        decision = "ALLOWED"
        if method == "CONNECT":
            conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            conn.settimeout(None)
            upstream.settimeout(None)
            tunnel(conn, upstream)
            return
        try:
            first, rest = data.split(b"\r\n", 1)
            meth, target, proto = first.decode().split(" ", 2)
            if target.startswith("http://"):
                after = target.split("://", 1)[1]
                path = "/" + after.split("/", 1)[1] if "/" in after else "/"
                data = f"{meth} {path} {proto}".encode() + b"\r\n" + rest
        except Exception:
            pass
        upstream.sendall(data)
        conn.settimeout(None)
        upstream.settimeout(None)
        tunnel(conn, upstream)
    except Exception as exc:
        audit("proxy", "error", bot=bot, error=repr(exc))
    finally:
        line = f"{now()} proxy bot={bot} dest={dest} decision={decision}"
        with PROXY_LOG.open("a") as f:
            f.write(line + "\n")
        audit("proxy", decision, bot=bot, dest=dest)
        try:
            conn.close()
        except OSError:
            pass


def start_proxy(policy: dict, stop: threading.Event) -> list[socket.socket]:
    socks: list[socket.socket] = []
    bind = policy.get("proxy_bind") or "127.0.0.1"

    def serve_port(bot: str, cfg: dict, lsock: socket.socket) -> None:
        lsock.settimeout(0.3)
        while not stop.is_set():
            try:
                conn, _ = lsock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=proxy_handle, args=(conn, bot, cfg), daemon=True).start()

    for bot, cfg in policy["bots"].items():
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind((bind, int(cfg["proxy_port"])))
        lsock.listen(32)
        socks.append(lsock)
        audit("proxy", "listen", bot=bot, addr=f"{bind}:{cfg['proxy_port']}")
        threading.Thread(target=serve_port, args=(bot, cfg, lsock), daemon=True).start()
    return socks


class Inotify:
    def __init__(self) -> None:
        libc_name = ctypes.util.find_library("c")
        self.libc = ctypes.CDLL(libc_name, use_errno=True)
        self.libc.inotify_init1.argtypes = [ctypes.c_int]
        self.libc.inotify_init1.restype = ctypes.c_int
        self.libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self.libc.inotify_add_watch.restype = ctypes.c_int
        self.fd = self.libc.inotify_init1(IN_CLOEXEC | IN_NONBLOCK)
        if self.fd < 0:
            raise OSError("inotify_init1 failed")
        self.wd_to_path: dict[int, str] = {}

    def add(self, path: str) -> None:
        wd = self.libc.inotify_add_watch(self.fd, path.encode(), IN_MASK)
        if wd >= 0:
            self.wd_to_path[wd] = path

    def add_tree(self, root: str) -> None:
        self.add(root)
        for dirpath, dirnames, _files in os.walk(root):
            for d in dirnames:
                self.add(os.path.join(dirpath, d))

    def read(self) -> list[tuple[str, int, str]]:
        events: list[tuple[str, int, str]] = []
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return events
        off = 0
        header = struct.Struct("iIII")
        while off + header.size <= len(data):
            wd, mask, _cookie, nlen = header.unpack_from(data, off)
            off += header.size
            name = data[off:off + nlen].rstrip(b"\x00").decode("utf-8", "replace")
            off += nlen
            base = self.wd_to_path.get(wd, "?")
            path = os.path.join(base, name) if name else base
            events.append((path, mask, name))
            if mask & IN_CREATE and mask & IN_ISDIR:
                self.add(path)
        return events


def start_monitor(policy: dict, stop: threading.Event) -> None:
    try:
        watcher = Inotify()
    except OSError as exc:
        audit("monitor", "inotify-unavailable", error=repr(exc))
        return
    homes = {name: cfg["home"] for name, cfg in policy["bots"].items()}
    for home in homes.values():
        if os.path.isdir(home):
            watcher.add_tree(home)

    mask_names = [
        (IN_ACCESS, "ACCESS"), (IN_OPEN, "OPEN"), (IN_MODIFY, "MODIFY"),
        (IN_ATTRIB, "ATTRIB"), (IN_CLOSE_WRITE, "CLOSE_WRITE"),
        (IN_CREATE, "CREATE"), (IN_DELETE, "DELETE"),
        (IN_MOVED_TO, "MOVED_TO"), (IN_Q_OVERFLOW, "OVERFLOW"),
    ]

    def which_home(path: str) -> str:
        for name, home in homes.items():
            try:
                if Path(path).resolve().is_relative_to(Path(home).resolve()):
                    return name
            except (OSError, ValueError):
                if path.startswith(home.rstrip("/") + "/") or path.rstrip("/") == home.rstrip("/"):
                    return name
        return "?"

    def loop() -> None:
        while not stop.is_set():
            r, _, _ = select.select([watcher.fd], [], [], 0.3)
            if not r:
                continue
            for path, mask, _name in watcher.read():
                kinds = [n for bit, n in mask_names if mask & bit]
                owner = which_home(path)
                audit("inotify", ",".join(kinds) or hex(mask), owner_bot=owner, path=path)

    threading.Thread(target=loop, daemon=True).start()
    audit("monitor", "watching", homes=",".join(homes.values()))


def cmd_serve(_args: argparse.Namespace) -> int:
    policy = load_policy()
    RUN.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    if PID_PATH.exists():
        try:
            old = int(PID_PATH.read_text().strip())
            if pid_is_running(old):
                sys.exit(f"already running as pid {old}; run: botjail stop")
        except ValueError:
            pass
    PID_PATH.write_text(str(os.getpid()) + "\n")
    stop = threading.Event()

    def handle_sig(_signum, _frame) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    broker_sock = None
    proxy_socks: list[socket.socket] = []
    try:
        nft_apply(policy)
        broker_sock = start_broker(policy, stop)
        proxy_socks = start_proxy(policy, stop)
        start_monitor(policy, stop)
        audit("serve", "ready", pid=os.getpid())
        print(f"botjail serve ready pid={os.getpid()} broker={BROKER_SOCK}", flush=True)
        for name, cfg in policy["bots"].items():
            print(f"  proxy {name} http://127.0.0.1:{cfg['proxy_port']}", flush=True)
        while not stop.is_set():
            stop.wait(0.4)
    finally:
        nft_clear()
        if broker_sock is not None:
            try:
                broker_sock.close()
            except OSError:
                pass
        for s in proxy_socks:
            try:
                s.close()
            except OSError:
                pass
        if BROKER_SOCK.exists():
            try:
                BROKER_SOCK.unlink()
            except OSError:
                pass
        if PID_PATH.exists():
            try:
                if PID_PATH.read_text().strip() == str(os.getpid()):
                    PID_PATH.unlink()
            except OSError:
                pass
        audit("serve", "stopped")
        print("botjail serve stopped", flush=True)
    return 0


def cmd_stop(_args: argparse.Namespace) -> int:
    pid = None
    if PID_PATH.exists():
        try:
            pid = int(PID_PATH.read_text().strip())
        except ValueError:
            pid = None
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(50):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.1)
                except OSError:
                    break
            else:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    sudo("kill", "-KILL", str(pid), check=False)
        except ProcessLookupError:
            pass
        except PermissionError:
            sudo("kill", "-TERM", str(pid), check=False)
            time.sleep(0.5)
    nft_clear()
    if BROKER_SOCK.exists():
        try:
            BROKER_SOCK.unlink()
        except OSError:
            sudo("rm", "-f", str(BROKER_SOCK), check=False)
    if PID_PATH.exists():
        try:
            PID_PATH.unlink()
        except OSError:
            sudo("rm", "-f", str(PID_PATH), check=False)
    print("stopped")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    policy = load_policy()
    running = False
    pid = None
    if PID_PATH.exists():
        try:
            pid = int(PID_PATH.read_text().strip())
            running = pid_is_running(pid)
        except ValueError:
            running = False
    print(f"serve: {'running pid=' + str(pid) if running else 'stopped'}")
    print(f"broker socket: {'yes' if BROKER_SOCK.exists() else 'no'}")
    print("nft table: ", end="")
    r = sudo("nft", "list", "table", "ip", NFT_TABLE, check=False,
             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    print("present" if r.returncode == 0 else "absent")
    for name, cfg in policy["bots"].items():
        user = cfg["user"]
        home = Path(cfg["home"])
        mode = oct(home.stat().st_mode & 0o777) if home.exists() else "missing"
        label = name
        if cfg.get("name"):
            label = f"{name} ({cfg['name']})"
        ident = f" id={cfg['id']}" if cfg.get("id") else ""
        print(f"  {label}: user={user} uid={cfg['uid']} home={home} mode={mode} proxy={cfg['proxy_port']}{ident}")
    return 0 if running else 1


def cmd_run(args: argparse.Namespace) -> int:
    policy = load_policy()
    bot = resolve_bot(policy, args.bot)
    cfg = policy["bots"][bot]
    cmd = list(args.cmd)
    if not cmd:
        print('usage: botjail run --bot "<name-or-id>" -- <cmd> [args...]', file=sys.stderr)
        return WRAP_ERR
    if not BROKER_SOCK.exists():
        print("botjail serve is not running (broker socket missing)", file=sys.stderr)
        return WRAP_ERR
    home = cfg["home"]
    user = cfg["user"]
    proxy = f"http://127.0.0.1:{int(cfg['proxy_port'])}"
    broker_inside = "/run/botjail/broker.sock"

    # Run as the bot user so filesystem UIDs and nft skuid match the
    # real Linux account. bwrap 0.12 as root refuses --uid without a
    # user ns; unprivileged bwrap as the bot user is the reliable path.
    # Merged-usr distros need /bin,/lib as symlinks, not binds of the symlink.
    bwrap: list[str] = [
        "sudo", "-n", "-u", user, "-H", "--", "bwrap",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--hostname", bot,
        "--die-with-parent",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--tmpfs", "/var/tmp",
        "--tmpfs", "/run",
        "--dir", "/run/botjail",
        "--dir", "/home",
        "--ro-bind", "/usr", "/usr",
        "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/sbin", "/sbin",
        "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", "/etc", "/etc",
        # Overlay AFTER the /usr bind, otherwise /usr/local is read-only.
        "--tmpfs", "/usr/local",
        "--dir", "/usr/local/bin",
        "--bind", home, home,
        "--bind", str(BROKER_SOCK), broker_inside,
        "--ro-bind", str(Path(__file__).resolve()), "/usr/local/bin/botjail",
        "--chdir", home,
        "--clearenv",
        "--setenv", "HOME", home,
        "--setenv", "USER", user,
        "--setenv", "LOGNAME", user,
        "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "HTTP_PROXY", proxy,
        "--setenv", "HTTPS_PROXY", proxy,
        "--setenv", "http_proxy", proxy,
        "--setenv", "https_proxy", proxy,
        "--setenv", "ALL_PROXY", proxy,
        "--setenv", "all_proxy", proxy,
        "--setenv", "NO_PROXY", "",
        "--setenv", "no_proxy", "",
        "--setenv", "BOTJAIL_BOT", bot,
        "--setenv", "BOTJAIL_BROKER", broker_inside,
        "--setenv", "SSL_CERT_FILE", "/etc/ssl/certs/ca-certificates.crt",
        "--setenv", "REQUESTS_CA_BUNDLE", "/etc/ssl/certs/ca-certificates.crt",
        "--setenv", "CURL_HOME", home,
        "--", *cmd,
    ]
    audit("run", "exec", bot=bot, cmd=" ".join(cmd))
    try:
        # Start from / so sudo -u is not stuck in a directory the bot cannot enter.
        proc = subprocess.run(bwrap, cwd="/")
    except FileNotFoundError as exc:
        print(f"wrapper failed: {exc}", file=sys.stderr)
        return WRAP_ERR
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="botjail", description="Per-bot isolation layer (prototype)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("setup", help="create demo users, homes, and secrets")
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("teardown", help="stop daemons; --purge also deletes demo users")
    s.add_argument("--purge", action="store_true")
    s.set_defaults(func=cmd_teardown)

    s = sub.add_parser("serve", help="run broker, proxy, monitor, and nft rules in the foreground")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("stop", help="stop serve and remove the nft table")
    s.set_defaults(func=cmd_stop)

    s = sub.add_parser("status", help="show daemon, users, and nft state")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("run", help="run a command as a bot inside the sandbox")
    s.add_argument("-b", "--bot", dest="bot_flag", help="bot key, display name, or id")
    s.add_argument("bot_pos", nargs="?", help="bot key, display name, or id")
    s.add_argument("cmd", nargs=argparse.REMAINDER)
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("secret", help="secret broker client")
    sec = s.add_subparsers(dest="secret_cmd", required=True)
    g = sec.add_parser("get", help="fetch a secret allowed for the calling bot")
    g.add_argument("name")

    return p


def parse_run_argv(args: list[str]) -> tuple[str | None, list[str]]:
    """Parse `run [--bot] <name-or-id> -- <cmd>` or the older `run <key> -- <cmd>`."""
    bot = None
    cmd: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "--bot"):
            if i + 1 >= len(args):
                break
            bot = args[i + 1]
            i += 2
            continue
        if a == "--":
            cmd = args[i + 1:]
            break
        if bot is None and not a.startswith("-"):
            bot = a
            i += 1
            continue
        # No explicit --; treat the rest as the command (legacy).
        cmd = args[i:]
        break
    return bot, cmd


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "run":
        bot, cmd = parse_run_argv(argv[1:])
        return int(cmd_run(argparse.Namespace(bot=bot, cmd=cmd)) or 0)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "secret" and args.secret_cmd == "get":
        return secret_get_client(args.name)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except subprocess.CalledProcessError as exc:
        print(f"command failed: {exc}", file=sys.stderr)
        sys.exit(exc.returncode or 1)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
