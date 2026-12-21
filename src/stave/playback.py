# playback.py - practice playback: synthesis, GStreamer output, position tracking
#
# SPDX-License-Identifier: GPL-3.0-or-later

import ctypes
import os
import tempfile
import threading
import wave

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, GObject, Gst

SAMPLE_RATE = 24000


# ------------------------------------------------------------------ synthesis

class _Note(ctypes.Structure):
    _fields_ = [("start", ctypes.c_double), ("dur", ctypes.c_double),
                ("pitch", ctypes.c_int), ("gain", ctypes.c_float)]


class _Click(ctypes.Structure):
    _fields_ = [("time", ctypes.c_double), ("accent", ctypes.c_int),
                ("gain", ctypes.c_float)]


def _load_synth():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    if os.environ.get("STAVE_LIBDIR"):
        candidates.append(os.path.join(os.environ["STAVE_LIBDIR"], "libstave-synth.so"))
    candidates += [
        os.path.join(here, "libstave-synth.so"),
        os.path.join(here, "..", "..", "build", "src", "synth", "libstave-synth.so"),
        "libstave-synth.so",
    ]
    for path in candidates:
        try:
            lib = ctypes.CDLL(path)
            break
        except OSError:
            continue
    else:
        raise RuntimeError("libstave-synth.so not found; build the project with meson first")
    lib.stave_render.argtypes = [ctypes.POINTER(_Note), ctypes.c_int,
                                 ctypes.POINTER(_Click), ctypes.c_int,
                                 ctypes.c_int, ctypes.POINTER(ctypes.c_int16), ctypes.c_long]
    lib.stave_render.restype = ctypes.c_int
    return lib


_synth = None


def render_wav(path, notes, clicks, length_s):
    """notes: [(start_s, dur_s, pitch, gain)], clicks: [(time_s, accent, gain)]."""
    global _synth
    if _synth is None:
        _synth = _load_synth()
    n_out = max(1, int(length_s * SAMPLE_RATE))
    c_notes = (_Note * max(1, len(notes)))(*[_Note(*n) for n in notes])
    c_clicks = (_Click * max(1, len(clicks)))(*[_Click(t, int(a), g) for t, a, g in clicks])
    out = (ctypes.c_int16 * n_out)()
    if _synth.stave_render(c_notes, len(notes), c_clicks, len(clicks), SAMPLE_RATE, out, n_out) != 0:
        raise MemoryError("not enough memory to render audio")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(bytes(out))


# ---------------------------------------------------------------- controller

class Practice(GObject.Object):
    """Turns a Score into sound and reports the score position while playing.

    Score time (ms at 100% tempo) and audio time are related by
        audio = countin + (score - start) / tempo
    """

    __gtype_name__ = "StavePractice"

    __gsignals__ = {
        # score position in ms; negative values mean "count-in, N beats left"
        "position": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    state = GObject.Property(type=str, default="stopped")  # stopped|preparing|playing|paused
    tempo = GObject.Property(type=float, default=1.0)
    metronome = GObject.Property(type=bool, default=False)
    count_in = GObject.Property(type=bool, default=True)
    loop = GObject.Property(type=bool, default=False)
    click_volume = GObject.Property(type=float, default=0.7)

    def __init__(self):
        super().__init__()
        Gst.init(None)
        self.score = None
        self.muted = set()
        self.cursor = None        # Measure where playback starts
        self.loop_end = None      # Measure that closes the loop (inclusive)
        self._start = 0.0
        self._end = 0.0
        self._countin_ms = 0.0
        self._beat_ms = 500.0
        self._generation = 0
        self._tick_id = 0
        self._last_pos = None
        self._tmpdir = tempfile.mkdtemp(prefix="stave-")
        self._wav = os.path.join(self._tmpdir, "practice.wav")

        self.pipeline = Gst.ElementFactory.make("playbin", "stave-player")
        if self.pipeline is None:
            raise RuntimeError("GStreamer playbin is not available")
        self.pipeline.set_property("video-sink", Gst.ElementFactory.make("fakesink", None))
        sink_name = os.environ.get("STAVE_AUDIO_SINK")
        if sink_name:  # e.g. "fakesink" for headless testing
            sink = Gst.ElementFactory.make(sink_name, None)
            if sink.find_property("sync"):
                sink.set_property("sync", True)
            self.pipeline.set_property("audio-sink", sink)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", self._on_eos)
        bus.connect("message::error", self._on_error)

        for prop in ("tempo", "metronome", "count-in", "click-volume"):
            self.connect(f"notify::{prop}", self._on_setting_changed)
        self.connect("notify::loop", self._on_setting_changed)

    # --------------------------------------------------------------- public

    def set_score(self, score):
        self.stop()
        self.score = score
        self.muted = set()
        self.cursor = score.measures[0] if score.measures else None
        self.loop_end = None

    def set_staff_muted(self, n, muted):
        (self.muted.add if muted else self.muted.discard)(n)
        self._on_setting_changed()

    def set_cursor(self, measure):
        """Start playback from this bar (restarts if already playing)."""
        self.cursor = measure
        if self.loop_end is not None and self.loop_end.index < measure.index:
            self.loop_end = None
        if self.state in ("playing", "paused", "preparing"):
            self._prepare(measure.start)

    def set_loop_end(self, measure):
        if self.cursor is not None and measure.index < self.cursor.index:
            self.cursor, measure = measure, self.cursor
        self.loop_end = measure
        self.loop = True

    def play(self):
        if self.score is None or self.cursor is None:
            return
        if self.state == "paused":
            self.pipeline.set_state(Gst.State.PLAYING)
            self.state = "playing"
            self._start_ticking()
        elif self.state == "stopped":
            self._prepare(self.cursor.start)

    def pause(self):
        if self.state == "playing":
            self.pipeline.set_state(Gst.State.PAUSED)
            self.state = "paused"
            self._stop_ticking()

    def toggle(self):
        if self.state in ("playing", "preparing"):
            self.pause() if self.state == "playing" else self.stop()
        else:
            self.play()

    def stop(self):
        self._generation += 1
        self.pipeline.set_state(Gst.State.NULL)
        self._stop_ticking()
        self._last_pos = None
        if self.state != "stopped":
            self.state = "stopped"

    def current_score_ms(self):
        return self._last_pos

    def cleanup(self):
        self.stop()
        try:
            os.unlink(self._wav)
            os.rmdir(self._tmpdir)
        except OSError:
            pass

    # -------------------------------------------------------------- private

    def _loop_range(self):
        start = self.cursor.start if self.cursor else 0.0
        if self.loop and self.loop_end is not None:
            return start, self.loop_end.end
        if self.loop and self.cursor is not None:
            return start, self.cursor.end      # loop the single bar
        return start, self.score.end_ms

    def _prepare(self, from_ms):
        """Render audio from score position `from_ms` in a worker thread."""
        self.pipeline.set_state(Gst.State.NULL)
        self._stop_ticking()
        self._generation += 1
        gen = self._generation
        self.state = "preparing"

        score = self.score
        loop_start, end = self._loop_range()
        start = from_ms if from_ms < end else loop_start
        f = max(0.1, self.tempo)
        m0 = score.measure_at(start)
        beat_ms = 60000.0 / max(1.0, m0.tempo) * 4.0 / max(1, m0.unit)
        countin_beats = m0.beats if self.count_in else 0
        countin_ms = countin_beats * beat_ms / f
        click_gain = self.click_volume

        notes = []
        for ev in score.events:
            if ev.on < start - 1 or ev.on >= end or ev.staff in self.muted:
                continue
            dur = min(ev.dur, end - ev.on)
            notes.append(((countin_ms + (ev.on - start) / f) / 1000.0, dur / f / 1000.0, ev.pitch, 0.8))
        clicks = [(i * beat_ms / f / 1000.0, i == 0, click_gain) for i in range(countin_beats)]
        if self.metronome:
            clicks += [((countin_ms + (t - start) / f) / 1000.0, acc, click_gain)
                       for t, acc in score.beats(start, end)]
        tail = 0.0 if self.loop else 0.6
        length = (countin_ms + (end - start) / f) / 1000.0 + tail

        self._start, self._end = start, end
        self._countin_ms, self._beat_ms = countin_ms, beat_ms / f

        def work():
            try:
                render_wav(self._wav, notes, clicks, length)
                err = None
            except Exception as e:  # report to the UI thread
                err = str(e)
            GLib.idle_add(self._prepared, gen, err)

        threading.Thread(target=work, daemon=True).start()

    def _prepared(self, gen, err):
        if gen != self._generation:
            return GLib.SOURCE_REMOVE
        if err:
            self.state = "stopped"
            self.emit("error", err)
            return GLib.SOURCE_REMOVE
        self.pipeline.set_property("uri", GLib.filename_to_uri(self._wav, None))
        self.pipeline.set_state(Gst.State.PLAYING)
        self.state = "playing"
        self._start_ticking()
        return GLib.SOURCE_REMOVE

    def _start_ticking(self):
        if not self._tick_id:
            self._tick_id = GLib.timeout_add(33, self._tick)

    def _stop_ticking(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0

    def _tick(self):
        ok, pos = self.pipeline.query_position(Gst.Format.TIME)
        if not ok:
            return GLib.SOURCE_CONTINUE
        audio_ms = pos / Gst.MSECOND
        if audio_ms < self._countin_ms:
            beats_left = int((self._countin_ms - audio_ms) // self._beat_ms) + 1
            self.emit("position", -float(beats_left))
            return GLib.SOURCE_CONTINUE
        score_ms = self._start + (audio_ms - self._countin_ms) * max(0.1, self.tempo)
        score_ms = min(score_ms, self._end)
        self._last_pos = score_ms
        self.emit("position", score_ms)
        return GLib.SOURCE_CONTINUE

    def _on_eos(self, bus, msg):
        if self.loop and self.state == "playing":
            # Jump back to the loop start, skipping the count-in.
            loop_start, _ = self._loop_range()
            if abs(self._start - loop_start) > 1:
                self._prepare(loop_start)
                return
            self.pipeline.seek_simple(Gst.Format.TIME,
                                      Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                                      int(self._countin_ms * Gst.MSECOND))
            return
        self.stop()

    def _on_error(self, bus, msg):
        err, _debug = msg.parse_error()
        self.stop()
        self.emit("error", err.message)

    def _on_setting_changed(self, *args):
        if self.state in ("playing", "preparing"):
            pos = self._last_pos
            m = self.score.measure_at(pos) if pos is not None else self.cursor
            self._prepare(m.start if m else 0.0)
        elif self.state == "paused":
            self.stop()
