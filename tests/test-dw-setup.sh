#!/usr/bin/env bash
# tools/dw-setup (harnest#458) offline: remote.py against a fake checkout whose
# venv/bin/dw is a stub, reached through dw-setup.py and a stub ssh that pipes
# the spec into it. No host is reached.
. "$(dirname "$0")/lib.sh"
wrap="$HARNEST/tools/dw-setup/dw-setup.py"
remote="$HARNEST/tools/dw-setup/remote.py"
co="$T/co"
mkdir -p "$co/venv/bin" "$co/.git/refs/heads"
echo "ref: refs/heads/develop" > "$co/.git/HEAD"
echo "abc1234def" > "$co/.git/refs/heads/develop"
# the stub dw: reports its argv and environment; --clients cursor writes Cursor's file
cat > "$co/venv/bin/dw" <<'EOF'
#!/bin/bash
echo "args: $*"
echo "home: $HOME"
echo "isolation: ${PYTHONNOUSERSITE-} ${GIT_CONFIG_GLOBAL-} cwd=$PWD"
echo "codex: ${CODEX_HOME-unset} xdg: ${XDG_CONFIG_HOME-unset} dwroot: ${DW_INSTALL_ROOT-unset} cuda: [${CUDA_VISIBLE_DEVICES-unset}]"
case " $* " in *" cursor "*|*"--clients=cursor"*)
  mkdir -p "$HOME/.cursor"; printf '{"mcpServers": {"dw": {"command": "/x/dw-mcp"}}}' > "$HOME/.cursor/mcp.json" ;;
esac
case " $* " in *" --status "*) echo "status err" >&2; exit 3 ;; esac
exit 0
EOF
printf '#!/bin/bash\necho mcp\n' > "$co/venv/bin/dw-mcp"
chmod +x "$co/venv/bin/dw" "$co/venv/bin/dw-mcp"
# the stub ssh: records its argv, runs the runner as the forced command would
printf '#!/usr/bin/env bash\necho "$*" > "%s"\nexec env CODEX_HOME=/real/codex XDG_CONFIG_HOME=/real/xdg DW_INSTALL_ROOT=/real/dw python3 "%s" --checkout "%s"\n' \
  "$T/ssh-args" "$remote" "$co" > "$T/bin/ssh"
chmod +x "$T/bin/ssh"
spec() { printf '%s' "$2" > "/tmp/dw-setup-t$$-$1.json"; echo "/tmp/dw-setup-t$$-$1.json"; }
q() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"d": d}))' "$T/out" "$1"; }
INSTALL='"--yes","--no-service","--no-desktop","--no-code","--no-open"'

# a case: seed, setup, edit by hand, setup again, status, stat
f="$(spec a '{"case":"C-F1665","steps":[
 {"write":".cursor/mcp.json","content":"{\"mcpServers\": {\"other\": {}}}"},
 {"mkdir":".gemini"},
 {"setup":['"$INSTALL"',"--clients","cursor"]},
 {"remove":".cursor/mcp.json"},
 {"setup":['"$INSTALL"',"--clients=gemini"]},
 {"setup":["--status","--json"]},
 {"stat":"'"$co"'/venv/bin/dw-mcp"},
 {"write":"alt/config.toml","content":"# alt\n[mcp_servers.other]\ncommand = \"/bin/echo\"\n"},
 {"write":"bad.toml","content":"[mcp_servers.other\n"},
 {"setup":["--status"],"codex_home":"alt"}]}')"
python3 "$wrap" "$f" > "$T/out"
eq  "a case: exits 0 when every step ran" 0 $?
eq  "ssh goes to the server's dw-setup alias, batch mode" "-T -o BatchMode=yes -o ConnectTimeout=10 dw-setup-lem" "$(cat "$T/ssh-args")"
eq  "the result is the host's runner, current" "True" "$(q 'd["runner_current"]')"
eq  "it names the deployed commit, read from .git" "abc1234def" "$(q 'd["runner"]["deployed"]')"
eq  "ten steps" "10" "$(q 'len(d["steps"])')"
eq  "the seed is in the tree before the first setup" \
  '{"mcpServers": {"other": {}}}' "$(q 'd["steps"][2]["before"][".cursor/mcp.json"]["text"]')"
eq  "the empty dir is listed" "dir" "$(q 'd["steps"][2]["before"][".gemini"]["type"]')"
eq  "setup runs dw setup with the case's flags" \
  "args: setup --yes --no-service --no-desktop --no-code --no-open --clients cursor" "$(q 'd["steps"][2]["stdout"].splitlines()[0]')"
eq  "setup's write is in the tree after it, hashed" \
  "$(printf '{"mcpServers": {"dw": {"command": "/x/dw-mcp"}}}' | shasum -a 256 | cut -d' ' -f1)" \
  "$(q 'd["steps"][2]["after"][".cursor/mcp.json"]["sha256"]')"
eq  "HOME is the temporary dir, not the caller's" "home: $(q 'd["home"]')" "$(q 'd["steps"][2]["stdout"].splitlines()[1]')"
eq  "CODEX_HOME, XDG_* and DW_* are not passed through, and no GPU" "codex: unset xdg: unset dwroot: unset cuda: []" \
  "$(q 'd["steps"][2]["stdout"].splitlines()[3]')"
eq  "no user site-packages or git config, and not run from the HOME" "isolation: 1 /dev/null cwd=/" "$(q 'd["steps"][2]["stdout"].splitlines()[2]')"
eq  "a remove takes the file out" "False" "$(q '".cursor/mcp.json" in d["steps"][3]["after"]')"
eq  "the same HOME through the case" "True" "$(q 'd["steps"][4]["after"][".cursor"]["type"] == "dir"')"
eq  "a non-zero exit and stderr are returned" "3 status err" "$(q 'str(d["steps"][5]["exit"]) + " " + d["steps"][5]["stderr"].strip()')"
eq  "stat: executable, in the checkout" "True True" "$(q 'str(d["steps"][6]["stat"]["exists"]) + " " + str(d["steps"][6]["stat"]["executable"])')"
eq  "a .json file that parses says so" "True" "$(q 'd["steps"][2]["before"][".cursor/mcp.json"]["parses"]')"
eq  "a .toml file that parses says so" "True" "$(q 'd["steps"][9]["before"]["alt/config.toml"]["parses"]')"
eq  "one that does not, with why" "False TOMLDecodeError" "$(q 'str(d["steps"][9]["before"]["bad.toml"]["parses"]) + " " + d["steps"][9]["before"]["bad.toml"]["parse_error"].split(":")[0]')"
eq  "codex_home sets CODEX_HOME under the HOME" "codex: $(q 'd["home"]')/alt" "$(q 'd["steps"][9]["stdout"].splitlines()[3].split(" xdg")[0]')"
eq  "and the step says where" "$(q 'd["home"]')/alt" "$(q 'd["steps"][9]["codex_home"]')"
eq  "the HOME is deleted afterwards" "True" "$(q 'd["cleaned"]')"
[ ! -e "$(q 'd["home"]')" ]
eq  "and is gone from disk" 0 $?

# refusals, before anything runs on the host
refuse() {  # refuse <name> <spec json> <words the error names>
  local f
  f="$(spec r '{"case":"C-F1","steps":['"$2"']}')"
  rm -f "$T/ssh-args"
  python3 "$wrap" "$f" > "$T/out"
  eq "refused: $1 (exit 2)" 2 $?
  has "refused: $1 (names it)" "$3" "$(cat "$T/out")"
  [ ! -e "$T/ssh-args" ]
  eq "refused: $1 (no ssh)" 0 $?
}
refuse "a .. path" '{"write":"../x","content":"y"}' "no empty, . or .. part"
refuse "an absolute path" '{"mkdir":"/etc/x"}' "relative"
refuse "a flag outside the list" '{"setup":["--port","9"]}' "is not one a case may pass"
refuse "dw agent smuggled as a flag" '{"setup":["agent"]}' "is not one a case may pass"
refuse "an install run without --no-service" '{"setup":["--yes","--no-open"]}' "missing --no-service"
refuse "an install run without --no-open" '{"setup":["--yes","--no-service"]}' "missing --no-open"
refuse "a --clients value with a path" '{"setup":["--status","--clients","../x"]}' "comma list"
refuse "two ops in a step" '{"mkdir":"a","remove":"b"}' "exactly one of"
refuse "an unknown key" '{"setup":["--status"],"shell":"id"}' "unknown key"
refuse "a stat with .." '{"stat":"/home/x/../../etc/passwd"}' "no .."
refuse "a .pth in the user site-packages" '{"write":".local/lib/python3.14/site-packages/x.pth","content":"import os"}' "never another dotfile"
refuse "a .gitconfig" '{"write":".gitconfig","content":"x"}' "never another dotfile"
refuse "a shell rc" '{"write":".bashrc","content":"x"}' "never another dotfile"
refuse "a mkdir of .config" '{"mkdir":".config/dw"}' "never another dotfile"
refuse "a codex_home outside HOME" '{"setup":["--status"],"codex_home":"../x"}' "no empty, . or .. part"
refuse "codex_home on a write" '{"write":"a","content":"b","codex_home":"c"}' "unknown key"
f="$(spec u '{"case":"C-F1","steps":[{"setup":["--uninstall","--yes"]}]}')"
python3 "$wrap" "$f" > "$T/out"
eq  "uninstall and status need no --no-service" 0 $?

# on the host: a stat outside the checkout, a seed through a symlink
f="$(spec s '{"case":"C-F1","steps":[{"stat":"/etc/passwd"}]}')"
python3 "$wrap" "$f" > "$T/out"
eq  "a stat outside the checkout fails the case" 1 $?
has "and says why" "stat takes a path in $co/venv/bin" "$(q 'd["steps"][0]["error"]')"
f="$(spec s2 '{"case":"C-F1","steps":[{"stat":"'"$co"'/dw/setup_cli.py"}]}')"
python3 "$wrap" "$f" > "$T/out"
eq  "a stat elsewhere in the checkout (dw's source) fails too" 1 $?
python3 - "$remote" "$co" <<'EOF' > "$T/out"
import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location("r", sys.argv[1]); r = importlib.util.module_from_spec(s); s.loader.exec_module(r)
real = r.tempfile.mkdtemp
def planted(**kw):  # a HOME where .cursor is a symlink out of it
    h = real(**kw); os.symlink("/tmp", os.path.join(h, ".cursor")); return h
r.tempfile.mkdtemp = planted
print(json.dumps(r.run({"case": "x", "steps": [{"write": ".cursor/mcp.json", "content": "x"}]}, sys.argv[2])))
EOF
has "a seed through a symlink is refused" "not a plain directory" "$(q 'd["steps"][0]["error"]')"
eq  "and the HOME is still deleted" "True" "$(q 'd["cleaned"]')"

# an out-of-date runner on the host is reported
sed "s/^VERSION = 1/VERSION = 1  # older/" "$remote" > "$T/old-remote.py"
sed -i.bak "s#$remote#$T/old-remote.py#" "$T/bin/ssh"
f="$(spec o '{"case":"C-F1","steps":[{"mkdir":"a"}]}')"
python3 "$wrap" "$f" > "$T/out"
eq  "a host runner that is not remote.py: runner_current false" "False" "$(q 'd["runner_current"]')"
has "and a note to reinstall it" "Don reinstalls it" "$(q 'd["runner_note"]')"

# ssh that answers with no JSON
printf '#!/usr/bin/env bash\necho "Permission denied (publickey)." >&2\nexit 255\n' > "$T/bin/ssh"
python3 "$wrap" "$f" > "$T/out"
eq  "no answer from the host: exit 1" 1 $?
has "and ssh's error" "publickey" "$(q 'd["stderr"]')"
rm -f /tmp/dw-setup-t$$-*.json
finish
