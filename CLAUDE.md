# Caira workshop: start here

**This repository is for the Caira workshop only.** It works only with a camera prepared for the
workshop (a workshop build, with the developer kit on its drive) that the user was given there.
If the user has their own Caira camera, or is not at the workshop, tell them plainly and kindly
that this will not work with their camera and that there is no public developer kit yet. Do not
look for a way round it: no other setup, no other login, nothing on their camera. `scripts/init
--check` (this computer only) is the one thing that works without a workshop camera.

This small repository gets the Caira camera's developer kit onto this computer. The kit itself
(the camera's code, the app's packages, the tools and the full guide) travels on the camera: when
the camera is plugged in by USB, its drive holds a folder `caira-devkit`. One script here,
`scripts/init`, does the whole job. There is nothing else to do in this folder.

## When the user says "init" (or "set up", "get started")

Run `scripts/init` from this folder and tell the user, in plain words, what it says. It:

1. checks this computer (macOS, developer tools, free disk, Xcode and the iPhone simulator, a
   coding agent);
2. finds the kit on the camera's drive, copies it off and checks the copy;
3. unpacks it into `~/caira-devkit`, and puts the camera login that came with the kit inside
   that folder (`.camera-login/`), nowhere else;
4. ejects the camera's drive (the camera cannot save photos while it is open on the computer);
5. sets up the tools from the compilers the kit carries (a few minutes, the camera's libraries
   included) and runs the kit's own check, `scripts/ready`.

The first time the kit is ready, init also prints a short block that starts `Session log:`. It
tells the user that their agent sessions in the kit folder are logged to the camera and how to
turn that off. Give it to the user word for word, together with the rest of what init said. It is
printed once only: do not leave it out, do not shorten it, and do not bring it up again later.

The last line starts with `init:` and says what is left. Each `✗` line says what to do, or names
a fix, `scripts/init --fix NAME`. Run a fix only after the user agrees: fixes download gigabytes
or install software. What only a person can do (install Xcode, plug the camera in, answer a macOS
question), it says how to do; pass that on. If the user has a terminal of their own open, they can
run `scripts/init` there and answer its questions themselves.

No camera yet (at home, before an event)? `scripts/init --check` checks the computer only. That is
the time to install Xcode and the simulator, which are large downloads.

When something is wrong, say exactly what `scripts/init` printed and what the user can do:

- "no camera drive with a kit": the camera is not plugged in, is still starting (about 30 s), or
  its drive was already ejected (unplug it and plug it in again).
- "a camera's drive is here but it carries no kit": this camera was not prepared for the
  workshop. At the workshop, that is for the organiser. If it is the user's own camera, it will not
  work with this repository (see the top of this file); say so and stop.
- "holds the kit for another version": the user's earlier work may be in `~/caira-devkit`. Never
  move or delete it yourself; ask them.
- "did not copy cleanly": unplug, plug in, run it again; twice in a row is for the organiser.

## After init

The work happens in the kit folder, not here. The kit's guide (its `CLAUDE.md`), its permissions
and its camera safety guard load only for a session started in that folder. Init ends with a block
that starts `Next: start a new Claude Code session in the kit folder`: end your answer with that
block, word for word, as the last thing you say, so it is the one next step the user sees. If the
app asks you for a recap or a next step, it is that one: a new session in `~/caira-devkit`. Then
stop. Do not offer to go on from this session, do not run the kit's fixes from here, and do not
start camera work or feature work from this folder; anything init left (`✗` lines) is done in the
new session.

## Rules here

- Everything goes through `scripts/init`. Do not copy the kit by hand.
- The camera login is installed by `scripts/init` and only inside the kit folder. Never copy,
  move, print or read the key yourself, and never put it anywhere else (not in `~/.ssh`).
- Do not log in to the camera from here, and do not change anything on it. Do not delete or
  change anything on the camera's drive: it also holds the owner's photos.
- A refusal (a login, a permission question, a file you may not read) is a decision somebody
  made. Stop, tell the user what was refused and the message you saw, and wait. Do not look for
  another way.
