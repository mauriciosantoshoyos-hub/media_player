# Media Player

![Start, song, film](docs/screens.png)

Open any sound or video. The ring is the song: click it to jump.

**Run** (gets the newest version, builds, starts)

    guix repl -- start.scm [FILE or FOLDER ...]

**Install**

    guix package -f guix.scm

**Test**

    guix shell -D -f guix.scm -- python3 -m unittest

| Key | |
|---|---|
| Space | ⏯ |
| ← → | 5 s (with Shift: 1 min) |
| ↑ ↓, wheel | 🔊 |
| P N | ⏮ ⏭ |
| F, double click | ⛶ |
| O M S Q | open, mute, subtitles, quit |

GPL v3 · [Buy me a coffee](https://buymeacoffee.com/mauriciosarr)
