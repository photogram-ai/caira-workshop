# AGENTS.md: for Codex (and other agents that read AGENTS.md)

The guide to this repository is `CLAUDE.md`, and all of it applies to you. Read it now: it is
short. In brief: when the user says "init", run `scripts/init`, tell them what it says, and when
it is done end with its `Next:` block, word for word: a new agent session in `~/caira-devkit`. When it prints a block that starts
`Session log:`, pass that block on word for word. Do nothing else from this folder.

`scripts/init` reads the camera's drive (`/Volumes/...`) and writes outside this folder
(`~/caira-devkit`, `~/caira-release`, `~/caira-toolchain`), and the kit's check reaches the camera
over the USB network. Codex's default sandbox allows none of that, so `scripts/init` needs the
user's approval to run outside the sandbox. Ask for it plainly ("this copies the developer kit
from the camera's drive into your home folder"). If they refuse, that is their decision: say what
could not be done, and do not look for another way.
