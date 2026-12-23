# score.py - MusicXML loading, layout and timing via Verovio
#
# SPDX-License-Identifier: GPL-3.0-or-later

import base64
import bisect
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import verovio

MEI = "{http://www.music-encoding.org/ns/mei}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"

# Extensions Verovio can read. MusicXML is the focus, the rest come for free.
SUPPORTED_SUFFIXES = (".musicxml", ".xml", ".mxl", ".mei", ".krn", ".abc")


@dataclass
class NoteEvent:
    id: str
    on: float      # ms in score time (tempo 100%)
    dur: float     # ms
    pitch: int     # MIDI pitch
    staff: int     # staff number (1-based)


@dataclass
class Measure:
    id: str
    number: str
    index: int
    start: float   # ms
    end: float     # ms
    qstart: float  # quarter notes
    qend: float
    tempo: float   # quarter notes per minute at the start of the bar
    beats: int     # meter count
    unit: int      # meter unit


@dataclass
class Staff:
    n: int
    label: str


@dataclass
class ScoreInfo:
    title: str = ""
    composer: str = ""
    staves: list = field(default_factory=list)


class ScoreError(Exception):
    pass


class Score:
    """A loaded score: engraving (SVG pages) plus a playable timeline."""

    def __init__(self):
        try:
            verovio.enableLog(False)
        except Exception:
            pass
        self.tk = verovio.toolkit()
        self.tk.setOptions({
            "svgViewBox": True,
            "svgTextAsPaths": True,   # librsvg can't use Verovio's embedded fonts
            "svgFormatRaw": True,
            "footer": "none",
            "header": "auto",
            "adjustPageHeight": False,
            "breaks": "auto",
            "pageMarginLeft": 30,
            "pageMarginRight": 30,
            "pageMarginTop": 30,
            "pageMarginBottom": 30,
        })
        self.path = None
        self.info = ScoreInfo()
        self.events = []
        self.measures = []
        self.page_count = 0
        self._entries = []
        self._tstamps = []
        self._active = []
        self._measure_starts = []
        self._q_points = []
        self._measure_page = {}
        self._svg_cache = {}
        self._layout_key = None

    # ---------------------------------------------------------------- loading

    def load(self, path):
        with open(path, "rb") as f:
            data = f.read()
        if data[:2] == b"PK":   # compressed MusicXML (.mxl) is a zip archive
            ok = self.tk.loadZipDataBase64(base64.b64encode(data).decode("ascii"))
        else:
            ok = self.tk.loadFile(path)
        if not ok:
            raise ScoreError("The file could not be read as a score")
        self.path = path
        self._layout_key = None
        self._svg_cache.clear()
        self._analyse()

    def _analyse(self):
        timemap = self.tk.renderToTimemap({"includeMeasures": True, "includeRests": False})
        if not timemap:
            raise ScoreError("The score contains no playable notes")

        staff_of, meter_of, labels, info = self._read_mei()
        self.info = info

        self._entries = timemap
        self._tstamps = [e["tstamp"] for e in timemap]
        self._q_points = [(e["qstamp"], e["tstamp"]) for e in timemap]
        end_ms = timemap[-1]["tstamp"]
        end_q = timemap[-1]["qstamp"]

        # Notes and the set of sounding notes after each timemap entry.
        self.events = []
        active = set()
        self._active = []
        for e in timemap:
            for nid in e.get("off", ()):
                active.discard(nid)
            for nid in e.get("on", ()):
                active.add(nid)
                v = self.tk.getMIDIValuesForElement(nid)
                pitch = int(v.get("pitch", 0) or 0)
                dur = float(v.get("duration", 0) or 0)
                if pitch > 0 and dur > 0:
                    self.events.append(NoteEvent(nid, e["tstamp"], dur, pitch, staff_of.get(nid, 1)))
            self._active.append(frozenset(active))

        # Bars.
        self.measures = []
        tempo = 120.0
        raw = []
        for e in timemap:
            if "tempo" in e:
                tempo = float(e["tempo"])
            if "measureOn" in e:
                raw.append((e["measureOn"], e["tstamp"], e["qstamp"], tempo))
        default_meter = (4, 4)
        for i, (mid, t, q, tmp) in enumerate(raw):
            nxt = raw[i + 1] if i + 1 < len(raw) else None
            beats, unit = meter_of.get(mid, default_meter)
            default_meter = (beats, unit)
            self.measures.append(Measure(
                id=mid, number=labels.get(mid, str(i + 1)), index=i,
                start=t, end=nxt[1] if nxt else end_ms,
                qstart=q, qend=nxt[2] if nxt else end_q,
                tempo=tmp, beats=beats, unit=unit))
        self._measure_starts = [m.start for m in self.measures]
        self.end_ms = end_ms

    def _read_mei(self):
        """Staff of every note, meter and number of every bar, labels, title."""
        root = ET.fromstring(self.tk.getMEI())
        info = ScoreInfo()

        t = root.find(f".//{MEI}titleStmt/{MEI}title")
        if t is not None:
            info.title = " ".join("".join(t.itertext()).split())
        for el in root.iter():
            if el.get("role") == "composer" or el.tag == f"{MEI}composer":
                text = " ".join("".join(el.itertext()).split())
                if text:
                    info.composer = text
                    break

        staff_of = {}
        meter_of = {}
        labels = {}
        staves = {}
        meter = None

        def staff_label(sd, n):
            lab = sd.find(f"{MEI}label")
            if lab is not None and "".join(lab.itertext()).strip():
                return " ".join("".join(lab.itertext()).split())
            return None

        for el in root.iter():
            tag = el.tag
            if tag in (f"{MEI}scoreDef", f"{MEI}staffDef"):
                count, unit = el.get("meter.count"), el.get("meter.unit")
                ms = el.find(f"{MEI}meterSig")
                if ms is not None:
                    count, unit = ms.get("count", count), ms.get("unit", unit)
                if count and unit:
                    try:
                        meter = (int(count.split("+")[0]), int(unit))
                    except ValueError:
                        pass
            if tag == f"{MEI}staffGrp":
                lab = el.find(f"{MEI}label")
                grp = " ".join("".join(lab.itertext()).split()) if lab is not None else ""
                defs = el.findall(f"{MEI}staffDef")
                for i, sd in enumerate(defs):
                    n = int(sd.get("n", "0") or 0)
                    if n and n not in staves:
                        name = staff_label(sd, n)
                        if not name and grp:
                            name = grp if len(defs) == 1 else f"{grp} {i + 1}"
                        staves[n] = name or f"Staff {n}"
            elif tag == f"{MEI}measure":
                mid = el.get(XML_ID)
                if el.get("n"):
                    labels[mid] = el.get("n")
                if meter:
                    meter_of[mid] = meter
                for st in el.iter(f"{MEI}staff"):
                    n = int(st.get("n", "1") or 1)
                    for note in st.iter(f"{MEI}note"):
                        staff_of[note.get(XML_ID)] = n

        info.staves = [Staff(n, staves[n]) for n in sorted(staves)]
        if not info.title and self.path:
            info.title = os.path.splitext(os.path.basename(self.path))[0]
        return staff_of, meter_of, labels, info

    # ----------------------------------------------------------------- layout

    def layout(self, width_px, height_px, zoom):
        """Lay the score out so that one page exactly fills width × height pixels."""
        scale = max(10, min(150, int(zoom)))
        pw = max(100, min(60000, int(width_px * 100 / scale)))
        ph = max(100, min(60000, int(height_px * 100 / scale)))
        key = (pw, ph, scale)
        if key == self._layout_key:
            return False
        self.tk.setOptions({"scale": scale, "pageWidth": pw, "pageHeight": ph})
        self.tk.redoLayout()
        self._layout_key = key
        self.page_count = self.tk.getPageCount()
        self._svg_cache.clear()
        self._measure_page = {}
        return True

    def svg(self, page):
        svg = self._svg_cache.get(page)
        if svg is None:
            svg = self.tk.renderToSVG(page)
            self._svg_cache[page] = svg
        return svg

    def page_of_measure(self, measure):
        page = self._measure_page.get(measure.id)
        if page is None:
            page = max(1, self.tk.getPageWithElement(measure.id))
            self._measure_page[measure.id] = page
        return page

    def measures_on_page(self, page):
        return [m for m in self.measures if self.page_of_measure(m) == page]

    # ----------------------------------------------------------------- timing

    def active_notes(self, ms):
        i = bisect.bisect_right(self._tstamps, ms) - 1
        return self._active[i] if i >= 0 else frozenset()

    def measure_at(self, ms):
        if not self.measures:
            return None
        i = bisect.bisect_right(self._measure_starts, ms) - 1
        return self.measures[max(0, i)]

    def q_to_ms(self, q):
        pts = self._q_points
        if q <= pts[0][0]:
            return pts[0][1]
        i = bisect.bisect_right(pts, (q, float("inf"))) - 1
        if i >= len(pts) - 1:
            lq, lt = pts[-1]
            tempo = self.measures[-1].tempo if self.measures else 120.0
            return lt + (q - lq) * 60000.0 / tempo
        (q0, t0), (q1, t1) = pts[i], pts[i + 1]
        return t0 if q1 == q0 else t0 + (t1 - t0) * (q - q0) / (q1 - q0)

    def beats(self, start_ms, end_ms):
        """Metronome beats (ms, accented) in [start_ms, end_ms)."""
        out = []
        for m in self.measures:
            if m.end <= start_ms or m.start >= end_ms:
                continue
            step = 4.0 / m.unit
            k = 0
            q = m.qstart
            while q < m.qend - 1e-6:
                t = self.q_to_ms(q)
                if start_ms - 1 <= t < end_ms:
                    out.append((t, k == 0))
                k += 1
                q = m.qstart + k * step
        return out
