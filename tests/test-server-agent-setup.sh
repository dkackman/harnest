#!/bin/bash
# scripts/server-agent-setup.sh (R18 Task 7): what it prints for each server,
# from the profile and a fake sudo that hands it a key. It applies nothing, so
# nothing here touches a server.
set -u
HARNEST="$(cd "$(dirname "$0")/.." && pwd)"
pass=0 fail=0
has() { case "$3" in *"$2"*) pass=$((pass + 1)) ;; *) fail=$((fail + 1)); echo "  FAIL: $1 (no [$2])" ;; esac; }
hasnt() { case "$3" in *"$2"*) fail=$((fail + 1)); echo "  FAIL: $1 (has [$2])" ;; *) pass=$((pass + 1)) ;; esac; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir "$T/bin"
printf '#!/bin/sh\n[ -n "${NOKEY:-}" ] && exit 1\necho ssh-ed25519 AAAAFAKE harnest-agent@minid\n' > "$T/bin/sudo"; chmod +x "$T/bin/sudo"
run() { (cd /tmp && PATH="$T/bin:$PATH" "$HARNEST/scripts/server-agent-setup.sh" "$@" 2>&1); }

lem="$(run lem)"
has "lem: the account, no sudo" "sudo useradd --create-home --user-group --shell /bin/bash harnest-agent" "$lem"
has "  traverse on Don's home for it alone" "sudo setfacl -m u:harnest-agent:--x /home/don" "$lem"
has "  the journal group" "usermod -aG systemd-journal harnest-agent" "$lem"
has "  its key" "echo 'ssh-ed25519 AAAAFAKE harnest-agent@minid' | sudo tee /home/harnest-agent/.ssh/authorized_keys" "$lem"
has "  the checkout as a safe.directory, in full" "--add safe.directory /home/don/diffusers-workflow" "$lem"
has "  the check by absolute path" "ssh lem 'id; test -w /home/don/diffusers-workflow || echo ro'" "$lem"
has "  its log from the journal" "journalctl _SYSTEMD_USER_UNIT=dw-serve.service" "$lem"
hasnt "  never o+x on the home" "o+x" "$lem"
has "  the HF cache check from the profile's hf_cache" "ls /mnt/cache/huggingface >/dev/null && echo hf-ok" "$lem"
mini="$(run mini-ai)"
has "mini-ai: its own primary group" "-GID \"\$CODE_GID\"" "$mini"
has "  Remote Login" "-a harnest-agent -t user com.apple.access_ssh" "$mini"
has "  search on Don's home for it alone" "chmod +a \"user:harnest-agent allow search\" /Users/don" "$mini"
has "  hf_cache read, from the profile" "find /Volumes/NVME/cache/HF_HOME -type f -exec chmod +a" "$mini"
has "  checks it is not in staff" "dsmemberutil checkmembership -U harnest-agent -G staff" "$mini"
has "  its log by absolute path" "tail -3 /Users/don/dw-serve.log" "$mini"
hasnt "no comment line to paste into zsh" "$(printf '\n#')" "$(printf '%s\n' "$mini" | sed -n '/=== 2/,/=== 3/p' | grep -v '^===')"
nokey="$(NOKEY=1 run lem)"
has "no key yet: block 1 only" "has no key yet" "$nokey"
hasnt "  and no account commands" "useradd" "$nokey"
run nowhere >/dev/null; [ $? -ne 0 ] && pass=$((pass + 1)) || { fail=$((fail + 1)); echo "  FAIL: an unknown host is refused"; }

echo "test-server-agent-setup.sh: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
