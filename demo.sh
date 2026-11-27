#!/usr/bin/env bash
# Prove BotJail isolation with a clear PASS/FAIL table.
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

echo "=== BotJail setup ==="
"$BJ" stop >/dev/null 2>&1 || true
"$BJ" setup
echo
echo "=== Starting broker / proxy / monitor ==="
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
  record "serve starts" "ready" "ready" "PASS"
elif [[ "$ready" != "2" ]]; then
  echo "serve did not become ready:"
  cat "$LOGDIR/serve.log"
  record "serve starts" "ready" "timeout" "FAIL"
fi

echo
echo "=== Running isolation tests ==="

# 1. bot-a writes a secret file into its own home
write_out="$LOGDIR/write-a.txt"
if "$BJ" run bot-a -- /bin/sh -c 'printf "top-secret-a\n" > "$HOME/secret.txt" && chmod 600 "$HOME/secret.txt" && cat "$HOME/secret.txt"' >"$write_out" 2>&1; then
  if grep -qx "top-secret-a" "$write_out" && sudo -n -- test -f /home/botjail-a/secret.txt; then
    pass_if "bot-a writes secret file" "write OK" "write OK" 1
  else
    pass_if "bot-a writes secret file" "write OK" "missing file" 0
  fi
else
  pass_if "bot-a writes secret file" "write OK" "run failed" 0
  echo "write output:"
  cat "$write_out"
fi

# 2. bot-b tries to read it from inside the sandbox (path must not be mounted)
sb_out="$LOGDIR/read-b-sandbox.txt"
set +e
"$BJ" run bot-b -- /bin/cat /home/botjail-a/secret.txt >"$sb_out" 2>&1
sb_rc=$?
set -e
if grep -qiE '^bwrap:|wrapper failed' "$sb_out"; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "wrapper error" 0
  cat "$sb_out"
elif [[ $sb_rc -eq 0 ]]; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "ALLOWED" 0
elif grep -qiE 'no such file|permission denied|not found' "$sb_out"; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "DENIED" 1
elif [[ $sb_rc -eq 125 ]]; then
  pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "wrapper error" 0
  cat "$sb_out"
else
  # Any non-zero without reading the secret still counts as denied, but show why.
  if grep -q "top-secret-a" "$sb_out"; then
    pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "LEAKED" 0
  else
    pass_if "bot-b reads bot-a file (sandbox)" "DENIED" "DENIED" 1
  fi
fi

# 3. bot-b tries to read it as the Linux user, outside bwrap (700 perms)
os_out="$LOGDIR/read-b-os.txt"
set +e
sudo -n -u botjail-b -- /bin/cat /home/botjail-a/secret.txt >"$os_out" 2>&1
os_rc=$?
set -e
if [[ $os_rc -eq 0 ]] || grep -q "top-secret-a" "$os_out"; then
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "ALLOWED" 0
elif grep -qi 'permission denied' "$os_out"; then
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "DENIED" 1
else
  pass_if "bot-b reads bot-a file (OS 700)" "DENIED" "unexpected" 0
  cat "$os_out"
fi

# 4. bot-a may fetch its own secret
own_out="$LOGDIR/secret-a.txt"
set +e
"$BJ" run bot-a -- /usr/local/bin/botjail secret get bot-a/db-password >"$own_out" 2>&1
own_rc=$?
set -e
if [[ $own_rc -eq 0 ]] && grep -qx "alpha-demo-secret-not-real" "$own_out"; then
  pass_if "bot-a gets own secret from broker" "ALLOWED" "ALLOWED" 1
else
  pass_if "bot-a gets own secret from broker" "ALLOWED" "DENIED/error" 0
  cat "$own_out"
fi

# 5. bot-b may not fetch bot-a's secret
xb_out="$LOGDIR/secret-b.txt"
set +e
"$BJ" run bot-b -- /usr/local/bin/botjail secret get bot-a/db-password >"$xb_out" 2>&1
xb_rc=$?
set -e
if [[ $xb_rc -eq 0 ]] || grep -q "alpha-demo-secret-not-real" "$xb_out"; then
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "ALLOWED" 0
elif grep -q "DENIED" "$xb_out"; then
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "DENIED" 1
else
  pass_if "bot-b gets bot-a secret from broker" "DENIED" "unexpected" 0
  cat "$xb_out"
fi

# 6. bot-a HTTPS to allowlisted host
allow_out="$LOGDIR/http-allow.txt"
set +e
"$BJ" run bot-a -- /usr/bin/curl -4 -sS -o /tmp/allow.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.com/ >"$allow_out" 2>&1
allow_rc=$?
set -e
allow_code="$(tr -d '\r' <"$allow_out" | tail -n 1)"
if [[ $allow_rc -eq 0 && "$allow_code" == "200" ]]; then
  pass_if "bot-a HTTPS to example.com (allowlist)" "ALLOWED" "ALLOWED" 1
else
  pass_if "bot-a HTTPS to example.com (allowlist)" "ALLOWED" "rc=$allow_rc code=$allow_code" 0
  cat "$allow_out"
fi

# 7. bot-a HTTPS to a host that is not on the allowlist
deny_out="$LOGDIR/http-deny.txt"
set +e
"$BJ" run bot-a -- /usr/bin/curl -4 -sS -o /tmp/deny.out -w "%{http_code}" --connect-timeout 8 --max-time 12 https://example.org/ >"$deny_out" 2>&1
deny_rc=$?
set -e
deny_code="$(tr -d '\r' <"$deny_out" | tail -n 1)"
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
  # curl failed to fetch — still blocked, but not a clean 403
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "BLOCKED (rc=$deny_rc)" 1
else
  pass_if "bot-a HTTPS to example.org (blocked)" "BLOCKED" "code=$deny_code" 0
  cat "$deny_out"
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
