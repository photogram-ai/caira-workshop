# Caira workshop: start here

> **This is for the Caira workshop only.** It works only with a camera that was prepared for the
> workshop and handed to you there: those cameras carry a special workshop build and the developer
> kit. A Caira camera you bought will not work with it, so please don't try it with your own
> camera. There is no public developer kit yet, and this repository is not one.

At the workshop you build your own features for the Caira camera with a coding agent (Claude
Code or Codex). This repository is only the starting point: the kit itself travels on the
workshop camera.

1. Plug the workshop camera into your Mac by USB and switch it on. Its drive appears after about 30 s.
2. Clone this repository and start your agent in it:
   ```sh
   git clone https://github.com/photogram-ai/caira-workshop.git && cd caira-workshop && claude
   ```
3. Tell it: **init**.

It checks your computer, copies the kit from the camera's drive into `~/caira-devkit`, and tells
you what is left. Then start your agent in `~/caira-devkit` and ask for a feature ("give me grid
lines" is a good first one).

Before the workshop, at home: run `scripts/init --check` (or tell your agent "check my computer").
It checks everything that needs no camera, so it is the one part you can do without a workshop
camera. Xcode and the iPhone simulator are about 12 GB: install them on your own internet.

You need: a Mac (macOS 13 or newer) with about 30 GB free, Xcode for app-side work, and Claude
Code or Codex. Without an agent, `scripts/init` in a terminal does the same and asks its questions
itself.

Licence: MPL 2.0, see `LICENSE`.
