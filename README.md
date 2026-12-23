# Stave

A GNOME 51 app (GTK 4 + libadwaita, Python) for reading **MusicXML** scores on
phones and tablets and **playing along** with them. Created with
[Claude](#made-with-claude).

<p align="center">
  <img src="docs/screenshots/phone-playing.png" width="240" alt="Score on a phone, the notes being played are highlighted">
  <img src="docs/screenshots/phone-loop-dark.png" width="240" alt="Looping bars 9–12 in dark style">
  <img src="docs/screenshots/phone-practice.png" width="240" alt="Practice sheet with tempo, metronome and parts">
</p>
<p align="center">
  <img src="docs/screenshots/tablet-landscape.png" width="740" alt="Two pages side by side on a landscape tablet">
</p>

## Download

Get the latest Flatpak from the
[Releases page](https://github.com/woidboy/stave/releases/latest):
`stave-aarch64.flatpak` for phones and ARM tablets, `stave-x86_64.flatpak` for PCs.
Then install it (the GNOME runtime comes from Flathub):

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user stave-aarch64.flatpak
```

See [NEWS.md](NEWS.md) for what changed in each release.

## Features

- **Fits the screen.** The music is re-flowed (not just zoomed) to exactly fill
  the screen, so each swipe is one page. On wide screens (landscape tablets,
  desktops) two pages are shown side by side. Notation size grows with the
  screen.
- **Zoom** by pinching the score with two fingers, with <kbd>Ctrl</kbd> +
  mouse wheel, from the main menu, or in *Practice → Notation Size* (50–200 %).
- **Follows the music.** Sounding notes are highlighted in the accent colour
  and pages turn automatically.
- **Practice controls** (bottom bar and *Practice* sheet):
  - speed 25–200 % (pitch never changes)
  - metronome click and one-bar count-in
  - mute any part to play it yourself over the others
  - **tap a bar** to start there, **long-press a bar** to loop from the
    selected bar to it; the loop button alone repeats a single bar
- Light/dark style and system accent colour, screen kept awake while playing.
- Opens `.musicxml`, `.xml`, compressed `.mxl`, plus MEI, Humdrum and ABC.
- Drag and drop a file onto the window, or open from the file manager.

Keyboard: <kbd>Space</kbd> play/pause, <kbd>Home</kbd> back to start,
<kbd>←</kbd>/<kbd>→</kbd> or <kbd>PgUp</kbd>/<kbd>PgDn</kbd> turn pages,
<kbd>L</kbd> loop, <kbd>M</kbd> metronome, <kbd>Ctrl</kbd>+<kbd>,</kbd> practice settings,
<kbd>Ctrl</kbd>+<kbd>+</kbd>/<kbd>-</kbd>/<kbd>0</kbd> zoom in/out/reset.

## Build and run

### On GitHub (easiest way to get a phone build)

Push the project to a GitHub repository. `.github/workflows/flatpak.yml` builds
`stave-aarch64.flatpak` (phones) and `stave-x86_64.flatpak` (PCs) on every push
to `main`. Download them from the workflow run's **Artifacts** (they come
zipped).

To publish a release: add a section for the new version at the top of
`NEWS.md` and a matching `<release>` in the metainfo file, set the version in
`meson.build` and `src/stave/main.py`, then push a tag:

```sh
git tag -a v0.2.0 -m "Stave 0.2.0"
git push origin v0.2.0
```

The workflow creates the GitHub release with that version's notes from
`NEWS.md` and attaches both Flatpak bundles.

On the phone:

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user stave-aarch64.flatpak   # pulls the GNOME 51 runtime from Flathub
flatpak run io.github.woidboy.Stave
```

### Flatpak on your own machine

```sh
flatpak install flathub org.gnome.Sdk//51 org.gnome.Platform//51
flatpak-builder --user --install --force-clean build-flatpak io.github.woidboy.Stave.json
flatpak run io.github.woidboy.Stave
```

For a phone (postmarketOS, Mobian, Librem 5, PinePhone…) build for `aarch64`
(`flatpak-builder --arch=aarch64 …`, natively or with qemu), or build a bundle:

```sh
flatpak-builder --arch=aarch64 --repo=repo --force-clean build-arm io.github.woidboy.Stave.json
flatpak build-bundle --arch=aarch64 repo stave-aarch64.flatpak io.github.woidboy.Stave
```

### From a checkout (development)

Needs GTK 4, libadwaita ≥ 1.5, librsvg, GStreamer (base + good plugins),
PyGObject, Meson and a C compiler, plus `pip install verovio`.

```sh
./run.sh            # builds the synth library, then starts the app
```

## How it works

```
MusicXML ──► Verovio ──► SVG pages ──► librsvg ──► Gtk.DrawingArea in Adw.Carousel
                │                         ▲
                │ timemap + MIDI pitches  │ CSS stylesheet colours sounding notes
                ▼                         │
          note events ──► C synth ──► WAV ──► GStreamer playbin ──► position ─┘
```

| File | Role |
|---|---|
| `src/stave/score.py` | Loads the score with Verovio, lays out pages for a given pixel size, builds the note/bar/beat timeline and maps notes to staves |
| `src/stave/scoreview.py` | `ScoreView` (carousel of pages, 1 or 2 per screen, re-flow on resize) and `ScorePage` (themed drawing, highlight, tap/long-press) |
| `src/stave/playback.py` | `Practice` controller: tempo, count-in, metronome, muting, looping; renders audio in a thread and reports the score position |
| `src/synth/stave-synth.c` | Small offline synthesizer (notes + clicks → 16-bit PCM), in C so it's fast on phone CPUs |
| `src/stave/window.py` | Main window, transport bar, file handling |
| `src/stave/practicedialog.py` | Practice sheet (bottom sheet on phones, dialog on tablets) |

Changing tempo, metronome or muted parts re-renders the audio from the current
bar, which takes a few milliseconds for typical scores.

### Why Verovio rather than OpenSheetMusicDisplay

OSMD is a good MusicXML renderer, but it is a browser (TypeScript/VexFlow)
library. Using it here would mean embedding a WebKitGTK web view and
bridging JavaScript and Python, which costs memory on phones and keeps the
notation out of native GTK widgets. Verovio has Python bindings, produces SVG
that librsvg draws natively, and its timemap gives exact note timings for
highlighting. OSMD's cursor and playback UI are still a useful reference for
the interaction design.

## Notes and limitations

- **Import order matters.** The Verovio wheel bundles its own HarfBuzz and
  exports its symbols. `stave/__init__.py` imports Verovio before GTK so it
  binds to its own copy; importing GTK first makes rendering crash.
- librsvg *adds* stylesheets rather than replacing them, so each highlight
  change re-parses that page's SVG (a few ms).
- Repeats and D.C./D.S. are played as written once (not expanded).
- Playback uses one built-in synth sound for every part; there is no General
  MIDI instrument mapping (a FluidSynth backend would be the natural next step).

## Made with Claude

Stave was created with [Claude](https://claude.ai), Anthropic's AI assistant:
the code, the icons, the screenshots and this README were written in
conversation with Claude, then built, tested and published by woidboy.

## Licence

GPL-3.0-or-later. Verovio is LGPL-3.0.
