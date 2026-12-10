# ready_lib.sh - the checklist machinery and the checks of this computer, shared by scripts/ready
# (in the kit) and scripts/init (in the small repository people clone first). Sourced, not run.
# The caller sets `mode` (ask | yes | none) before calling ready_setup_looks, defines its own
# check_NAME / fix_NAME functions beside the ones here, and calls `run NAME` for each line.
#
# A check prints its line and returns 0 (ready), 1 (not ready) or 2 (a warning). One that can be
# fixed sets FIX (the fix's name) and FIXQ (the question to ask). A fix returns 0 when done, 3 when
# it handed over to the person (a window opened), anything else when it failed.

# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

toolchain_dest="${CAIRA_TOOLCHAIN:-$HOME/caira-toolchain}"

# ---------------------------------------------------------------- looks
ready_setup_looks() {
    tty=0; [ -t 1 ] && tty=1
    if [ "$tty" = 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-dumb}" != dumb ]; then
        G=$'\033[32m'; R=$'\033[31m'; Y=$'\033[33m'; D=$'\033[2m'; B=$'\033[1m'; N=$'\033[0m'; CL=$'\r\033[K'
    else
        G=; R=; Y=; D=; B=; N=; CL=
    fi
    # fixes are offered only to a person at a terminal
    if [ "$mode" = ask ] && { [ "$tty" != 1 ] || ! { : </dev/tty; } 2>/dev/null; }; then mode=none; fi
    FIX=; FIXQ=; failed=""; warned=""
}

banner() {
    cat <<'EOF'
                            ⣾⠟⢿⡆
                            ⠻⠶⠿⠃
    ⢀⣀⣀⣀         ⣀⣀⣀⣀⡀⢀⣀⣀⡀  ⢀⣀⣀   ⣀⣀⣀ ⢀⣀⣀⣀     ⢀⣀⣀⣀⣀⢀⣀⣀⣀
 ⢀⣴⠿⠛⠋⠉⠙⠻⢷⣤   ⣠⣶⠿⠛⠉⠉⠛⠻⣿⣍⢹⡇  ⣿⠉⢹⡇ ⢸⡟⠉⣿⠿⠛⠋⠉⢻⡇ ⢀⣴⡿⠛⠉⠉⠉⠛⠿⡏⠉⣿
⢰⡿⠁⣠⡾⠟⠛⠻⣶⣤⡿⠃ ⣼⡟⢁⣴⡿⠛⠛⠿⣶⣿⠹⣿⡇  ⣿ ⢸⡇ ⢸⡇  ⣠⣶⠾⠿⠛⠃⢠⡿⠃⣠⡾⠟⠛⠻⢷⣄  ⣿
⣿⠁⢸⡟        ⢰⣿ ⣾⡏    ⠘⣿ ⢹⡇  ⣿ ⢸⡇ ⢸⡇ ⣸⡟     ⣾⠇⢰⡿⠁    ⢻⡇ ⣿
⢿⡄⠸⣷⡀   ⣠⣤⣤⡀⠘⣿ ⢻⣧⡀   ⣰⣿ ⣼⡇  ⣿ ⢸⡇ ⢸⡇ ⣿⡇     ⢻⣇⠘⣿⣄   ⢀⣾⠇ ⣿
⠘⢿⣄⠈⠻⠷⠶⠾⠛⢁⣽⠇ ⠹⣷⣄⠙⠿⠶⠶⠿⠛⣿⣼⢿⡇  ⣿ ⢸⡇ ⢸⡇ ⣿⡇     ⠈⢿⣦⡈⠛⠷⠶⠾⠟⠁⡀ ⣿
  ⠙⠿⢶⣤⣤⣴⠾⠟⠉   ⠈⠻⠷⣶⣤⣤⣴⡾⢿⣭⣼⡇  ⢿⣤⣼⠇ ⠸⣷⣤⣿⠃       ⠙⠻⢶⣦⣤⣤⡶⠿⣧⣤⡿
EOF
}

# the banner (in a terminal wide enough) or one plain line. HEADLINE is the line under it.
ready_header() {
    local cols; cols="$(tput cols 2>/dev/null || echo 80)"
    if [ "$tty" = 1 ] && [ "${cols:-80}" -ge 60 ]; then
        echo; banner; printf '\n %s%s%s\n' "$D" "$1" "$N"
    else
        echo "caira developer kit: $1"
    fi
}

checking() { [ "$tty" = 1 ] && printf '   %s· %s ...%s' "$D" "$1" "$N"; return 0; }
ok()      { printf '%s   %s✓%s %s\n' "$CL" "$G" "$N" "$*"; }
bad()     { printf '%s   %s✗%s %s\n' "$CL" "$R" "$N" "$*"; }
warn()    { printf '%s   %s!%s %s\n' "$CL" "$Y" "$N" "$*"; }
skipped() { printf '%s   %s○ %s%s\n' "$CL" "$D" "$*" "$N"; }
hint()    { printf '       %s%s%s\n' "$D" "$*" "$N"; }
section() { printf '\n %s%s%s\n' "$B" "$*" "$N"; }

# ---------------------------------------------------------------- helpers
is_mac() { [ "$(uname -s)" = Darwin ]; }
gb_free() { df -Pk "${1:-$HOME}" 2>/dev/null | awk 'NR == 2 { printf "%d", $4 / 1048576 }'; }
have_toolchain() { [ -x "$toolchain_dest/llvm/bin/clang" ] && [ -d "$toolchain_dest/halide" ] && [ -d "$toolchain_dest/sysroot/usr/include" ]; }
have_xcode() { is_mac && [ -d /Applications/Xcode.app ] || xcode-select -p 2>/dev/null | grep -q '\.app/Contents/Developer'; }
sim_runtime() { xcrun simctl list runtimes 2>/dev/null | sed -nE 's/^(iOS [0-9.]+).*/\1/p' | tail -n 1; }

# HOST PORT: true when the port answers within about 2 s. On a Mac this is Apple's own nc (exempt
# from macOS's local-network prompt) with -G, which bounds the connection attempt; its -w alone does
# not, and an address that drops packets silently then holds nc for over a minute.
port_open() {
    if is_mac && [ -x /usr/bin/nc ]; then
        /usr/bin/nc -z -G 2 -w 2 "$1" "$2" >/dev/null 2>&1
    elif command -v nc >/dev/null 2>&1; then
        nc -z -w 2 "$1" "$2" >/dev/null 2>&1
    elif command -v timeout >/dev/null 2>&1; then
        timeout 2 bash -c ": </dev/tcp/$1/$2" >/dev/null 2>&1
    else
        return 1
    fi
}

ask() {   # QUESTION: true when the fix may run now
    case "$mode" in
        yes) return 0 ;;
        none) return 1 ;;
    esac
    local a; printf '       %s→ %s [Y/n]%s ' "$Y" "$1" "$N"; read -r a </dev/tty || a=n
    case "$a" in ""|y|Y|yes|Yes|YES) return 0 ;; *) return 1 ;; esac
}

# run NAME: check_NAME, and when it is not ready and names a fix, offer the fix and check again.
# The script's own name (ready_self, e.g. "scripts/ready") is what the printed fix command starts with.
run() {
    local name="$1" rc
    FIX=; FIXQ=; "check_$name"; rc=$?
    [ "$rc" = 0 ] && return 0
    if [ -n "$FIX" ]; then
        if ask "$FIXQ"; then
            local f="$FIX" fr
            "fix_$f"; fr=$?
            if [ "$fr" = 0 ]; then FIX=; FIXQ=; "check_$name"; rc=$?; [ "$rc" = 0 ] && return 0
            elif [ "$fr" != 3 ]; then hint "that did not work; the lines above say why"; fi
        elif [ "$mode" = none ]; then
            hint "fix: ${ready_self:-scripts/ready} --fix $FIX   ($(echo "$FIXQ" | sed 's/?.*//'))"
        fi
    fi
    if [ "$rc" = 1 ]; then failed="$failed $name"; else warned="$warned $name"; fi
    return "$rc"
}

# ---------------------------------------------------------------- this computer
check_system() {
    checking "this computer"
    case "$(uname -s)" in
        Darwin)
            local v arch; v="$(sw_vers -productVersion 2>/dev/null)"
            arch="Intel"; [ "$(uname -m)" = arm64 ] && arch="Apple silicon"
            if ! [ "${v%%.*}" -ge 13 ] 2>/dev/null; then
                bad "macOS $v: this needs macOS 13 or newer"; hint "update macOS in System Settings > General > Software Update"; return 1
            fi
            if [ "$arch" = Intel ] && ! have_toolchain; then
                warn "macOS $v on an Intel Mac: app work is fine, but the camera's compiler is published for Apple silicon only"
                hint "changes to the camera itself need an Apple-silicon Mac (or Linux)"; return 2
            fi
            ok "macOS $v on $arch"; return 0 ;;
        Linux)
            warn "Linux: you can change the camera, but app work needs a Mac with Xcode"; return 2 ;;
        *)
            bad "$(uname -s) is not supported: use a Mac"; return 1 ;;
    esac
}

check_devtools() {
    checking "developer tools"
    local t miss=""
    if is_mac && ! xcode-select -p >/dev/null 2>&1; then miss="Apple's command line tools"; fi
    for t in git make curl ssh python3; do command -v "$t" >/dev/null 2>&1 || miss="$miss $t"; done
    if [ -z "$miss" ]; then ok "developer tools (git, make, curl, ssh, python3)"; return 0; fi
    bad "missing:$miss"
    if is_mac; then FIX=clt; FIXQ="open Apple's installer for them? (a window opens; about 5 minutes)"
    else hint "install them with your package manager (for example: sudo apt install git make curl openssh-client python3)"; fi
    return 1
}

# what is still to arrive on this disk: the kit and its builds, the compilers, Xcode, the simulator
check_disk() {
    checking "free disk"
    local free need=3; free="$(gb_free)"
    have_toolchain || need=$((need + 9))
    if is_mac; then
        have_xcode || need=$((need + 4))
        [ -n "$(sim_runtime)" ] || need=$((need + 8))
    fi
    if [ -z "$free" ]; then warn "could not read the free disk space"; return 2; fi
    if [ "$free" -ge "$need" ]; then ok "$free GB free"; return 0; fi
    bad "$free GB free, and about $need GB is still to arrive"
    hint "make room (Downloads, Trash, unused apps), then run ${ready_self:-scripts/ready} again"
    return 1
}

# ---------------------------------------------------------------- the app's tools
check_xcode() {
    checking "Xcode"
    local sel out; sel="$(xcode-select -p 2>/dev/null)"
    if ! have_xcode; then
        bad "Xcode is not installed (free; about 4 GB)"
        FIX=xcode; FIXQ="open Xcode in the App Store?"
        hint "install it, open it once, then run ${ready_self:-scripts/ready} again"; return 1
    fi
    case "$sel" in
        *.app/Contents/Developer) ;;
        *) bad "Xcode is installed but not the one selected"
           hint "run this in Terminal (it asks for your Mac password): sudo xcode-select -s /Applications/Xcode.app"; return 1 ;;
    esac
    if out="$(xcodebuild -version 2>&1)"; then ok "$(echo "$out" | head -n 1)"; return 0; fi
    case "$out" in
        *icense*) bad "Xcode's licence is not accepted yet"
                  hint "run this in Terminal (it asks for your Mac password): sudo xcodebuild -license accept" ;;
        *)        bad "Xcode has not finished setting up"
                  hint "open Xcode once and let it install its components, then run ${ready_self:-scripts/ready} again" ;;
    esac
    return 1
}

check_simulator() {
    checking "iPhone simulator"
    local r; r="$(sim_runtime)"
    if [ -n "$r" ]; then ok "iPhone simulator ($r)"; return 0; fi
    bad "the iPhone simulator is not installed"
    FIX=simulator; FIXQ="download it now? about 8 GB"
    return 1
}

# which coding agents are installed on this computer (not: which one is running this)
agents_installed() {
    local have=""
    { command -v claude >/dev/null 2>&1 || [ -d /Applications/Claude.app ]; } && have="Claude Code"
    { command -v codex >/dev/null 2>&1 || [ -d /Applications/Codex.app ]; } && have="${have:+$have and }Codex"
    echo "$have"
}

# ---------------------------------------------------------------- fixes
fix_clt()       { xcode-select --install; echo "       finish the installer window, then run ${ready_self:-scripts/ready} again"; return 3; }
fix_xcode()     { open "macappstore://apps.apple.com/app/id497799835"; echo "       install Xcode, open it once, then run ${ready_self:-scripts/ready} again"; return 3; }
fix_simulator() { xcodebuild -downloadPlatform iOS; }
