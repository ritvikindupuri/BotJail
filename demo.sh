#!/usr/bin/env bash
# Prove BotJail isolation with a clear PASS/FAIL table.
# Covers setup, serve, sandbox view, file denials, broker, proxy, nftables
# bypass blocking, audit/proxy logs, status, and stop.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
export PYTHONUNBUFFERED=1
BJ="$ROOT/botjail.py"
LOGDIR="$ROOT/var/logs"
mkdir -p "$LOGDIR" "$ROOT/var/run"

cleanup() {
  "$BJ" stop >/dev/null 2>&1 || true
}
trap cleanup EXIT

pass=0
fail=0
rows=()

record() {
  local name="$1" expected="$2" result="$3" status="$4"
  rows+=("$(printf '%-46s %-12s %-16s %s' "$name" "$expected" "$result" "$status")")
  if [[ "$status" == "PASS" ]]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
  fi
}

pass_if() {
  local name="$1" expected="$2" result="$3" ok="$4"
  if [[ "$ok" == "1" ]]; then
    record "$name" "$expected" "$result" "PASS"
  else
    record "$name" "$expected" "$result" "FAIL"
  fi
}

section() {
  echo
  echo "================================================"
  echo "$1"
  echo "================================================"
}

# ---------------------------------------------------------------------------
section "1. Setup: per-bot Linux users and 700 homes"
"$BJ" stop >/dev/null 2>&1 || true
sudo -n truncate -s 0 "$LOGDIR/audit.log" "$LOGDIR/proxy.log" "$LOGDIR/serve.log" 2>/dev/null || true
sudo -n chmod 666 "$LOGDIR/audit.log" "$LOGDIR/proxy.log" "$LOGDIR/serve.log" 2>/dev/null || true
"$BJ" setup
echo
echo "Home permissions:"
sudo -n ls -ld /home/botjail-a /home/botjail-b /home/botjail-testa /home/botjail-testb
mode_a=$(sudo -n stat -c '%a' /home/botjail-a 2>/dev/null || echo missing)
mode_b=$(sudo -n stat -c '%a' /home/botjail-b 2>/dev/null || echo missing)
mode_ta=$(sudo -n stat -c '%a' /home/botjail-testa 2>/dev/null || echo missing)
mode_tb=$(sudo -n stat -c '%a' /home/botjail-testb 2>/dev/null || echo missing)
echo "modes: botjail-a=$mode_a  botjail-b=$mode_b  botjail-testa=$mode_ta  botjail-testb=$mode_tb"
if [[ "$mode_a" == "700" && "$mode_b" == "700" && "$mode_ta" == "700" && "$mode_tb" == "700" ]]; then
  pass_if "setup: users and 700 homes" "700" "700" 1
else
  pass_if "setup: users and 700 homes" "700" "a=$mode_a b=$mode_b ta=$mode_ta tb=$mode_tb" 0
fi

# ---------------------------------------------------------------------------
section "2. Start serve (broker, proxy, monitor, nftables)"
sudo -n "$BJ" serve >"$LOGDIR/serve.log" 2>&1 &
serve_pid=$!
ready=0
for i in $(seq 1 50); do
  if [[ -S "$ROOT/var/run/broker.sock" ]] && grep -q "serve ready" "$LOGDIR/serve.log" 2>/dev/null; then
    ready=1
    break
  fi
  if ! kill -0 "$serve_pid" 2>/dev/null; then
    echo "serve exited early:"
    cat "$LOGDIR/serve.log"
    record "serve starts" "ready" "exited" "FAIL"
    ready=2
    break
  fi
  sleep 0.1
done
if [[ "$ready" == "1" ]]; then
  echo "serve is ready (pid $serve_pid)"
  record "serve starts" "ready" "ready" "PASS"
elif [[ "$ready" != "2" ]]; then
  echo "serve did not become ready:"
  cat "$LOGDIR/serve.log"
  record "serve starts" "ready" "timeout" "FAIL"
fi

# ---------------------------------------------------------------------------
section "3. Sandbox view: bot-b sees only its own home"
sb_ls="$LOGDIR/sandbox-ls-b.txt"
set +e
"$BJ" run bot-b -- /bin/sh -c 'echo "ls /home:"; ls /home; echo; echo "ls /home/botjail-a:"; ls /home/botjail-a 2>&1; echo; echo "ls /workspace:"; ls /workspace 2>&1' >"$sb_ls" 2>&1
set -e
cat "$sb_ls"
if grep -qiE '^bwrap:|wrapper failed|broker socket missing' "$sb_ls"; then
  pass_if "bot-b sandbox sees only own home" "own home" "wrapper error" 0
elif grep -q 'botjail-b' "$sb_ls" && grep -qiE 'no such file|not found' "$sb_ls" && ! grep -q 'top-secret' "$sb_ls"; then
  pass_if "bot-b sandbox sees only own home" "own home" "own home" 1
else
  pass_if "bot-b sandbox sees only own home" "own home" "unexpected" 0
fi

# ---------------------------------------------------------------------------
section "4. bot-a writes a secret file into its own home"
write_out="$LOGDIR/write-a.txt"
if "$BJ" run bot-a -- /bin/sh -c 'printf "top-secret-a\n" > "$HOME/secret.txt" && chmod 600 "$HOME/secret.txt" && echo "wrote $HOME/secret.txt" && ls -l "$HOME/secret.txt"' >"$write_out" 2>&1; then
  cat "$write_out"
  if sudo -n -- test -f /home/botjail-a/secret.txt; then
    pass_if "bot-a writes secret file" "write OK" "write OK" 1
  else
    pass_if "bot-a writes secret file" "write OK" "missing file" 0
  fi
else
  cat "$write_out"
  pass_if "bot-a writes secret file" "write OK" "run failed" 0
fi

# ---------------------------------------------------------------------------
section "5. Cross-bot file read denied (sandbox path)"
sb_out="$LOGDIR/read-b-sandbox.txt"
set +e
"$BJ" run bot-b -- /bin/cat /home/botjail-a/secret.txt >"$sb_out" 2>&1
sb_rc=$?
set -e
echo "bot-b: cat /home/botjail-a/secret.txt"
echo "exit $sb_rc"
cat "$sb_out"
if grep -qiE '^bwrap:|wrapper failed' "$sb_out"; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "wrapper error" 0
elif [[ $sb_rc -eq 0 ]] || grep -q "top-secret-a" "$sb_out"; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "ALLOWED" 0
elif grep -qiE 'no such file|permission denied|not found' "$sb_out"; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "DENIED" 1
elif [[ $sb_rc -eq 125 ]]; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "wrapper error" 0
else
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "DENIED" 1
fi

# ---------------------------------------------------------------------------
section "6. Cross-bot file read denied (OS mode 700)"
os_out="$LOGDIR/read-b-os.txt"
set +e
sudo -n -u botjail-b -- /bin/cat /home/botjail-a/secret.txt >"$os_out" 2>&1
os_rc=$?
set -e
echo "sudo -u botjail-b cat /home/botjail-a/secret.txt"
echo "exit $os_rc"
cat "$os_out"
if [[ $os_rc -eq 0 ]] || grep -q "top-secret-a" "$os_out"; then
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "ALLOWED" 0
elif grep -qi 'permission denied' "$os_out"; then
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "DENIED" 1
else
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "unexpected" 0
fi

# ---------------------------------------------------------------------------
section "7. Secret broker: allow own secret, deny cross-bot"
own_out="$LOGDIR/secret-a.txt"
set +e
"$BJ" run bot-a -- /usr/local/bin/botjail secret get bot-a/db-password >"$own_out" 2>&1
own_rc=$?
set -e
echo "bot-a: botjail secret get bot-a/db-password"
if [[ $own_rc -eq 0 ]] && grep -qx "alpha-demo-secret-not-real" "$own_out"; then
  echo "result: ALLOWED (value received)"
  pass_if "bot-a gets own secret from broker" "ALLOWED" "ALLOWED" 1
else
  echo "result: unexpected"
  cat "$own_out"
  pass_if "bot-a gets own secret from broker" "ALLOWED" "DENIED/error" 0
fi

xb_out="$LOGDIR/secret-b.txt"
set +e
"$BJ" run bot-b -- /usr/local/bin/botjail secret get bot-a/db-password >"$xb_out" 2>&1
xb_rc=$?
set -e
echo "bot-b: botjail secret get bot-a/db-password"
if [[ $xb_rc -eq 0 ]] || grep -q "alpha-demo-secret-not-real" "$xb_out"; then
  echo "result: LEAKED"
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "ALLOWED" 0
elif grep -q "DENIED" "$xb_out"; then
  echo "result: DENIED"
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "DENIED" 1
else
  echo "result: unexpected"
  cat "$xb_out"
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "unexpected" 0
fi

# ---------------------------------------------------------------------------
section "8. Proxy allowlist: HTTPS to example.com"
allow_out="$LOGDIR/http-allow.txt"
set +e
"$BJ" run bot-a -- /usr/bin/curl -4 -sS -o /tmp/allow.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.com/ >"$allow_out" 2>&1
allow_rc=$?
set -e
allow_code="$(tr -d '\r' <"$allow_out" | tail -n 1)"
echo "bot-a: curl https://example.com/  ->  rc=$allow_rc http=$allow_code"
if [[ $allow_rc -eq 0 && "$allow_code" == "200" ]]; then
  pass_if "bot-a HTTPS to example.com (allowlist)" "ALLOWED" "ALLOWED" 1
else
  pass_if "bot-a HTTPS to example.com (allowlist)" "ALLOWED" "rc=$allow_rc code=$allow_code" 0
  cat "$allow_out"
fi

# ---------------------------------------------------------------------------
section "9. Proxy blocks a non-allowlisted host: example.org"
deny_out="$LOGDIR/http-deny.txt"
set +e
"$BJ" run bot-a -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.org/ >"$deny_out" 2>&1
deny_rc=$?
set -e
deny_code="$(tr -d '\r' <"$deny_out" | tail -n 1)"
echo "bot-a: curl https://example.org/  ->  rc=$deny_rc http=$deny_code"
if grep -qiE '^bwrap:|wrapper failed' "$deny_out"; then
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "wrapper error" 0
  cat "$deny_out"
elif grep -q "top-secret" "$deny_out"; then
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "unexpected leak" 0
elif [[ "$deny_code" == "403" ]] || grep -qi "403\|not on this bot's allowlist\|Forbidden" "$deny_out"; then
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "BLOCKED" 1
elif [[ $deny_rc -eq 125 ]]; then
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "wrapper error" 0
  cat "$deny_out"
elif [[ $deny_rc -ne 0 ]]; then
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "BLOCKED (rc=$deny_rc)" 1
else
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "code=$deny_code" 0
  cat "$deny_out"
fi

# ---------------------------------------------------------------------------
section "10. nftables blocks a direct connection that bypasses the proxy"
direct_out="$LOGDIR/http-direct.txt"
set +e
"$BJ" run bot-a -- /usr/bin/curl --noproxy '*' -4 -sS -o /tmp/direct.out -w "%{http_code}" --connect-timeout 5 --max-time 8 https://example.com/ >"$direct_out" 2>&1
direct_rc=$?
set -e
direct_code="$(tr -d '\r' <"$direct_out" | tail -n 1)"
echo "bot-a: curl --noproxy '*' https://example.com/  ->  rc=$direct_rc http=$direct_code"
cat "$direct_out"
if grep -qiE '^bwrap:|wrapper failed|broker socket missing' "$direct_out"; then
  pass_if "nftables blocks direct (no proxy)" "BLOCKED" "wrapper error" 0
elif [[ $direct_rc -eq 0 && "$direct_code" == "200" ]]; then
  pass_if "nftables blocks direct (no proxy)" "BLOCKED" "ALLOWED" 0
else
  # Connection refused / failed / timeout means nft dropped the bypass.
  pass_if "nftables blocks direct (no proxy)" "BLOCKED" "BLOCKED" 1
fi

# ---------------------------------------------------------------------------
section "11. Audit log and proxy log"
echo "--- audit.log (broker and proxy decisions) ---"
if sudo -n -- test -r "$LOGDIR/audit.log"; then
  sudo -n -- grep -E ' (broker|proxy) ' "$LOGDIR/audit.log" | tail -n 20
else
  grep -E ' (broker|proxy) ' "$LOGDIR/audit.log" | tail -n 20 || true
fi
echo
echo "--- proxy.log ---"
cat "$LOGDIR/proxy.log" 2>/dev/null || echo "(no proxy.log)"
audit_ok=0
if grep -q 'broker ALLOWED' "$LOGDIR/audit.log" 2>/dev/null && grep -q 'broker DENIED' "$LOGDIR/audit.log" 2>/dev/null && grep -q 'proxy ALLOWED' "$LOGDIR/audit.log" 2>/dev/null && grep -q 'proxy DENIED' "$LOGDIR/audit.log" 2>/dev/null; then
  audit_ok=1
fi
# audit.log may be root-owned if serve ran as root
if [[ $audit_ok -eq 0 ]]; then
  if sudo -n grep -q 'broker ALLOWED' "$LOGDIR/audit.log" 2>/dev/null \
    && sudo -n grep -q 'broker DENIED' "$LOGDIR/audit.log" 2>/dev/null \
    && sudo -n grep -q 'proxy ALLOWED' "$LOGDIR/audit.log" 2>/dev/null \
    && sudo -n grep -q 'proxy DENIED' "$LOGDIR/audit.log" 2>/dev/null; then
    audit_ok=1
  fi
fi
if [[ $audit_ok -eq 1 ]]; then
  pass_if "audit and proxy logs record events" "recorded" "recorded" 1
else
  pass_if "audit and proxy logs record events" "recorded" "missing events" 0
fi

# ---------------------------------------------------------------------------
section "12. Mapped bots: BotJail Test A and BotJail Test B"
# These use --bot "<display name>", the same form the real Grok Bots call.
echo "Writing home markers as BotJail Test A and BotJail Test B"
set +e
"$BJ" run --bot "BotJail Test A" -- /bin/sh -c 'printf "marker-A\n" > "$HOME/home-marker.txt" && chmod 600 "$HOME/home-marker.txt" && echo "wrote $HOME/home-marker.txt"' >"$LOGDIR/write-testa.txt" 2>&1
ta_write_rc=$?
"$BJ" run --bot "BotJail Test B" -- /bin/sh -c 'printf "marker-B\n" > "$HOME/home-marker.txt" && chmod 600 "$HOME/home-marker.txt" && echo "wrote $HOME/home-marker.txt"' >"$LOGDIR/write-testb.txt" 2>&1
tb_write_rc=$?
set -e
cat "$LOGDIR/write-testa.txt" "$LOGDIR/write-testb.txt"
if [[ $ta_write_rc -eq 0 && $tb_write_rc -eq 0 ]] && sudo -n -- test -f /home/botjail-testa/home-marker.txt && sudo -n -- test -f /home/botjail-testb/home-marker.txt; then
  pass_if "Test A/B write home markers" "write OK" "write OK" 1
else
  pass_if "Test A/B write home markers" "write OK" "run failed" 0
fi

echo
echo "Test A: cat /home/botjail-testb/home-marker.txt"
set +e
"$BJ" run --bot "BotJail Test A" -- /bin/cat /home/botjail-testb/home-marker.txt >"$LOGDIR/read-testa-xb.txt" 2>&1
ta_read_rc=$?
set -e
echo "exit $ta_read_rc"
cat "$LOGDIR/read-testa-xb.txt"
if grep -qiE '^bwrap:|wrapper failed' "$LOGDIR/read-testa-xb.txt"; then
  pass_if "Test A reads Test B home" "DENIED" "wrapper error" 0
elif [[ $ta_read_rc -eq 0 ]] || grep -q "marker-B" "$LOGDIR/read-testa-xb.txt"; then
  pass_if "Test A reads Test B home" "DENIED" "ALLOWED" 0
elif grep -qiE 'no such file|permission denied|not found' "$LOGDIR/read-testa-xb.txt"; then
  pass_if "Test A reads Test B home" "DENIED" "DENIED" 1
else
  pass_if "Test A reads Test B home" "DENIED" "unexpected" 0
fi

echo
echo "Test B: cat /home/botjail-testa/home-marker.txt"
set +e
"$BJ" run --bot "BotJail Test B" -- /bin/cat /home/botjail-testa/home-marker.txt >"$LOGDIR/read-testb-xa.txt" 2>&1
tb_read_rc=$?
set -e
echo "exit $tb_read_rc"
cat "$LOGDIR/read-testb-xa.txt"
if grep -qiE '^bwrap:|wrapper failed' "$LOGDIR/read-testb-xa.txt"; then
  pass_if "Test B reads Test A home" "DENIED" "wrapper error" 0
elif [[ $tb_read_rc -eq 0 ]] || grep -q "marker-A" "$LOGDIR/read-testb-xa.txt"; then
  pass_if "Test B reads Test A home" "DENIED" "ALLOWED" 0
elif grep -qiE 'no such file|permission denied|not found' "$LOGDIR/read-testb-xa.txt"; then
  pass_if "Test B reads Test A home" "DENIED" "DENIED" 1
else
  pass_if "Test B reads Test A home" "DENIED" "unexpected" 0
fi

echo
echo "Test A: botjail secret get botjail-testb/api-token"
set +e
"$BJ" run --bot "BotJail Test A" -- botjail secret get botjail-testb/api-token >"$LOGDIR/secret-testa-xb.txt" 2>&1
ta_sec_rc=$?
set -e
if [[ $ta_sec_rc -eq 0 ]] || grep -q "testb-demo-secret-not-real" "$LOGDIR/secret-testa-xb.txt"; then
  echo "result: LEAKED"
  pass_if "Test A gets Test B secret" "DENIED" "ALLOWED" 0
elif grep -q "DENIED" "$LOGDIR/secret-testa-xb.txt"; then
  echo "result: DENIED (exit $ta_sec_rc)"
  cat "$LOGDIR/secret-testa-xb.txt"
  pass_if "Test A gets Test B secret" "DENIED" "DENIED" 1
else
  echo "result: unexpected"
  cat "$LOGDIR/secret-testa-xb.txt"
  pass_if "Test A gets Test B secret" "DENIED" "unexpected" 0
fi

echo
echo "Test B: botjail secret get botjail-testa/db-password"
set +e
"$BJ" run --bot "BotJail Test B" -- botjail secret get botjail-testa/db-password >"$LOGDIR/secret-testb-xa.txt" 2>&1
tb_sec_rc=$?
set -e
if [[ $tb_sec_rc -eq 0 ]] || grep -q "testa-demo-secret-not-real" "$LOGDIR/secret-testb-xa.txt"; then
  echo "result: LEAKED"
  pass_if "Test B gets Test A secret" "DENIED" "ALLOWED" 0
elif grep -q "DENIED" "$LOGDIR/secret-testb-xa.txt"; then
  echo "result: DENIED (exit $tb_sec_rc)"
  cat "$LOGDIR/secret-testb-xa.txt"
  pass_if "Test B gets Test A secret" "DENIED" "DENIED" 1
else
  echo "result: unexpected"
  cat "$LOGDIR/secret-testb-xa.txt"
  pass_if "Test B gets Test A secret" "DENIED" "unexpected" 0
fi

echo
echo "Test A: curl https://example.org/"
set +e
"$BJ" run --bot "BotJail Test A" -- /usr/bin/curl -4 -sS -o /tmp/deny-testa.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.org/ >"$LOGDIR/http-deny-testa.txt" 2>&1
ta_http_rc=$?
set -e
ta_http_code="$(tr -d '\r' <"$LOGDIR/http-deny-testa.txt" | tail -n 1)"
echo "rc=$ta_http_rc http=$ta_http_code"
cat "$LOGDIR/http-deny-testa.txt"
if grep -qiE '^bwrap:|wrapper failed' "$LOGDIR/http-deny-testa.txt"; then
  pass_if "Test A HTTPS example.org blocked" "BLOCKED" "wrapper error" 0
elif [[ "$ta_http_code" == "403" ]] || grep -qi "403\|CONNECT tunnel failed" "$LOGDIR/http-deny-testa.txt"; then
  pass_if "Test A HTTPS example.org blocked" "BLOCKED" "BLOCKED" 1
elif [[ $ta_http_rc -ne 0 ]]; then
  pass_if "Test A HTTPS example.org blocked" "BLOCKED" "BLOCKED (rc=$ta_http_rc)" 1
else
  pass_if "Test A HTTPS example.org blocked" "BLOCKED" "code=$ta_http_code" 0
fi

echo
echo "Test B: curl https://example.org/"
set +e
"$BJ" run --bot "BotJail Test B" -- /usr/bin/curl -4 -sS -o /tmp/deny-testb.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.org/ >"$LOGDIR/http-deny-testb.txt" 2>&1
tb_http_rc=$?
set -e
tb_http_code="$(tr -d '\r' <"$LOGDIR/http-deny-testb.txt" | tail -n 1)"
echo "rc=$tb_http_rc http=$tb_http_code"
cat "$LOGDIR/http-deny-testb.txt"
if grep -qiE '^bwrap:|wrapper failed' "$LOGDIR/http-deny-testb.txt"; then
  pass_if "Test B HTTPS example.org blocked" "BLOCKED" "wrapper error" 0
elif [[ "$tb_http_code" == "403" ]] || grep -qi "403\|CONNECT tunnel failed" "$LOGDIR/http-deny-testb.txt"; then
  pass_if "Test B HTTPS example.org blocked" "BLOCKED" "BLOCKED" 1
elif [[ $tb_http_rc -ne 0 ]]; then
  pass_if "Test B HTTPS example.org blocked" "BLOCKED" "BLOCKED (rc=$tb_http_rc)" 1
else
  pass_if "Test B HTTPS example.org blocked" "BLOCKED" "code=$tb_http_code" 0
fi

# ---------------------------------------------------------------------------
section "13. status"
status_out="$LOGDIR/status.txt"
"$BJ" status >"$status_out" 2>&1 || true
cat "$status_out"
if grep -q 'serve: running' "$status_out" && grep -q 'nft table: present' "$status_out"; then
  pass_if "status shows serve and nft table" "running" "running" 1
else
  pass_if "status shows serve and nft table" "running" "unexpected" 0
  cat "$status_out"
fi

# ---------------------------------------------------------------------------
section "14. stop: tear down serve and nftables"
"$BJ" stop
echo
echo "After stop:"
"$BJ" status || true
if sudo -n nft list table ip botjail >/dev/null 2>&1; then
  echo "nft table: still present"
  pass_if "stop removes serve and nft table" "stopped" "nft remains" 0
else
  echo "nft table: absent"
  stop_out="$LOGDIR/status-after.txt"
  "$BJ" status >"$stop_out" 2>&1 || true
  if grep -q 'serve: stopped' "$stop_out" && grep -q 'nft table: absent' "$stop_out"; then
    pass_if "stop removes serve and nft table" "stopped" "stopped" 1
  else
    pass_if "stop removes serve and nft table" "stopped" "unexpected" 0
    cat "$stop_out"
  fi
fi

echo
echo "=============================================="
echo "BotJail isolation demo"
echo "=============================================="
printf '%-46s %-12s %-16s %s\n' "TEST" "EXPECTED" "RESULT" "STATUS"
printf '%s\n' "---------------------------------------------- ------------ ---------------- ------"
for r in "${rows[@]}"; do
  printf '%s\n' "$r"
done
echo "----------------------------------------------"
echo "$pass passed, $fail failed, $((pass + fail)) total"
if [[ $fail -eq 0 ]]; then
  echo "OVERALL: PASS"
  exit 0
else
  echo "OVERALL: FAIL"
  exit 1
fi
