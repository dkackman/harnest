#!/usr/bin/env bash
# scripts/agent-exec and scripts/gh-route (R18): what an agent session's
# command runs inside once sudo has made it harnest-agent or harnest-tester.
# A temp HOME stands in for the agent's; a stub gh prints the token it got.
. "$(dirname "$0")/lib.sh"
A="$T/agent/bin"
mkdir -p "$A/route" "$T/home/.local/bin" "$T/home/.config/harnest"
cp "$HARNEST/scripts/agent-exec" "$HARNEST/scripts/gh-route" "$A/"
ln -s ../gh-route "$A/route/gh"
printf '#!/bin/sh\necho "token=${GH_TOKEN:-} github=${GITHUB_TOKEN:-}"\n' > "$T/home/.local/bin/gh"
chmod +x "$T/home/.local/bin/gh"
envf="$T/home/.config/harnest/env"
run() { HOME="$T/home" "$A/agent-exec" "$@"; }

out="$(run true 2>&1)"
eq  "agent-exec: no env file exits 78" 78 $?
has "  and says so" "agent-exec: no ~/.config/harnest/env" "$out"

printf 'export FOO=bar\n' > "$envf"
chmod 644 "$envf"
run true >/dev/null 2>&1
eq  "agent-exec: an env file others can read exits 78" 78 $?
chmod 640 "$envf"
run true >/dev/null 2>&1
eq  "agent-exec: one its group can read exits 78" 78 $?

chmod 600 "$envf"
eq  "agent-exec: sources a 0600 env file" "bar" "$(run sh -c 'echo $FOO')"
eq  "agent-exec: PATH starts with the router, then the agent's own bin" \
    "$A/route:$T/home/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" "$(run sh -c 'echo $PATH')"
eq  "agent-exec: execs the command's own status" 3 "$(run sh -c 'exit 3'; echo $?)"
eq  "agent-exec: umask 002, so don (in the session's group) can rework what the session made" \
    0002 "$(umask 022; run sh -c umask)"

cat > "$envf" <<'EOF'
export GH_TOKEN_DW=tok-dw
export GH_TOKEN_HARNEST=tok-harnest
export GH_TOKEN="$GH_TOKEN_DW"
export GITHUB_TOKEN=stray
EOF
chmod 600 "$envf"
eq  "gh-route: -R harnest gets the harnest token" "token=tok-harnest github=" "$(run gh issue list -R dkackman/harnest)"
eq  "gh-route: --repo=dw gets the dw token" "token=tok-dw github=" "$(run gh issue view 1 --repo=dkackman/diffusers-workflow)"
eq  "gh-route: a repo URL counts" "token=tok-harnest github=" "$(run gh issue list -R https://github.com/dkackman/harnest)"
eq  "gh-route: gh api repos/<dw>/... gets the dw token" "token=tok-dw github=" "$(run gh api repos/dkackman/diffusers-workflow/issues)"
eq  "gh-route: gh api /repos/<harnest>/... too" "token=tok-harnest github=" "$(run gh api /repos/dkackman/harnest/contents/README.md)"
eq  "gh-route: another repo gets no token" "token= github=" "$(run gh api repos/someone/else)"
eq  "gh-route: so does -R another repo" "token= github=" "$(run gh issue list -R someone/else)"

git init -q "$T/clone" && git -C "$T/clone" remote add origin https://github.com/dkackman/diffusers-workflow.git
eq  "gh-route: no repo named, a dw clone's origin decides" "token=tok-dw github=" "$(cd "$T/clone" && run gh issue list)"
git init -q "$T/clone2" && git -C "$T/clone2" remote add origin git@github.com:dkackman/harnest.git
eq  "gh-route: an ssh origin counts" "token=tok-harnest github=" "$(cd "$T/clone2" && run gh pr list)"
mkdir -p "$T/plain"
eq  "gh-route: no repo at all gets no token" "token= github=" "$(cd "$T/plain" && run gh api user)"

cred() { printf 'protocol=https\nhost=github.com\npath=%s\n\n' "$1" | run gh auth git-credential get; }
eq  "gh-route: a git push to dw gets the dw token" "token=tok-dw github=" "$(cred dkackman/diffusers-workflow.git)"
eq  "gh-route: one to harnest gets the harnest token" "token=tok-harnest github=" "$(cred dkackman/harnest)"
eq  "gh-route: one to another repo gets none" "token= github=" "$(cred someone/else.git)"

mkdir -p "$T/other"; ln -s "$A/gh-route" "$T/other/gh"
eq  "gh-route: the router under another name is not the real gh" "token=tok-harnest github=" \
    "$(HOME="$T/home" GH_TOKEN_HARNEST=tok-harnest PATH="$A/route:$T/other:$T/home/.local/bin:/usr/bin:/bin" "$A/route/gh" issue list -R dkackman/harnest)"

printf 'export GH_TOKEN_DW=x\n' > "$envf"; chmod 600 "$envf"
rm "$T/home/.local/bin/gh"
out="$(HOME="$T/home" PATH="$A/route" "$A/route/gh" issue list -R dkackman/harnest 2>&1)"
eq  "gh-route: with no real gh on PATH it fails" 127 $?
has "  and says so" "gh-route: no gh" "$out"

finish
