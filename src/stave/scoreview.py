# scoreview.py - swipeable, screen-sized score pages
#
# SPDX-License-Identifier: GPL-3.0-or-later

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Rsvg", "2.0")
from gi.repository import Adw, Gdk, GLib, GObject, Graphene, Gtk, Rsvg


def _css_color(rgba):
    return "rgb({:.0f},{:.0f},{:.0f})".format(rgba.red * 255, rgba.green * 255, rgba.blue * 255)


def _accent(widget):
    sm = Adw.StyleManager.get_default()
    if hasattr(sm, "get_accent_color_rgba"):          # libadwaita >= 1.6
        return sm.get_accent_color_rgba()
    from gi.repository import Gdk
    c = Gdk.RGBA()
    c.parse("#78aeed" if sm.get_dark() else "#1c71d8")
    return c


class ScorePage(Gtk.DrawingArea):
    """One engraved page, drawn with librsvg in the theme's colours."""

    __gtype_name__ = "StaveScorePage"

    def __init__(self, view, page):
        super().__init__(hexpand=True, vexpand=True)
        self.view = view
        self.page = page
        self._handle = None
        self._svg = None
        self._geom = {}
        self._geom_size = None
        self._css_key = None
        self.set_draw_func(self._draw)

        click = Gtk.GestureClick()
        click.connect("released", self._on_click)
        self.add_controller(click)
        press = Gtk.GestureLongPress()
        press.connect("pressed", self._on_long_press)
        self.add_controller(press)

    # -------------------------------------------------------------- drawing

    def handle(self):
        if self._handle is None:
            if self._svg is None:
                self._svg = self.view.score.svg(self.page).encode("utf-8")
            self._handle = Rsvg.Handle.new_from_data(self._svg)
        return self._handle

    def _viewport(self, w, h):
        vp = Rsvg.Rectangle()
        vp.x, vp.y, vp.width, vp.height = 0, 0, w, h
        return vp

    def measure_rect(self, measure, w, h):
        if self._geom_size != (w, h):
            self._geom, self._geom_size = {}, (w, h)
        r = self._geom.get(measure.id)
        if r is None:
            ok, ink, _logical = self.handle().get_geometry_for_layer("#" + measure.id, self._viewport(w, h))
            r = (ink.x, ink.y, ink.width, ink.height) if ok else None
            self._geom[measure.id] = r
        return r

    def _draw(self, area, cr, w, h):
        view = self.view
        ink, acc = view.ink, view.accent

        if view.pinch_scale != 1.0:
            # Live preview while pinching: scale the current page around the
            # fingers; the music is re-flowed when the gesture ends.
            ok, p = view.compute_point(self, Graphene.Point().init(*view.pinch_center))
            cx, cy = (p.x, p.y) if ok else (w / 2, h / 2)
            cr.translate(cx, cy)
            cr.scale(view.pinch_scale, view.pinch_scale)
            cr.translate(-cx, -cy)

        # Bar selection and loop range, behind the notes.
        sel = [m for m in view.selected_measures() if view.score.page_of_measure(m) == self.page]
        for m in sel:
            r = self.measure_rect(m, w, h)
            if r:
                cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.13)
                cr.rectangle(*r)
                cr.fill()
        cur = view.cursor
        if cur is not None and view.score.page_of_measure(cur) == self.page:
            r = self.measure_rect(cur, w, h)
            if r:
                cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.9)
                cr.rectangle(r[0] - 3, r[1] - 6, 3, r[3] + 12)
                cr.fill()

        ids = view.highlighted
        css_key = (ids, ink.to_string(), acc.to_string())
        if css_key != self._css_key:
            # librsvg adds stylesheets up rather than replacing them, so start
            # from a fresh handle (parsing one page takes a few milliseconds).
            self._handle = None
            handle = self.handle()
            css = "svg {{ color: {0}; fill: {0}; }}".format(_css_color(ink))
            if ids:
                css += ", ".join("#" + i for i in ids)
                css += " {{ color: {0}; fill: {0}; }}".format(_css_color(acc))
            handle.set_stylesheet(css.encode("utf-8"))
            self._css_key = css_key
        self.handle().render_document(cr, self._viewport(w, h))

    # ---------------------------------------------------------------- input

    def _measure_at(self, x, y):
        w, h = self.get_width(), self.get_height()
        for m in self.view.score.measures_on_page(self.page):
            r = self.measure_rect(m, w, h)
            if r and r[0] <= x <= r[0] + r[2] and r[1] - 8 <= y <= r[1] + r[3] + 8:
                return m
        return None

    def _on_click(self, gesture, n_press, x, y):
        m = self._measure_at(x, y)
        if m is not None:
            self.view.emit("measure-activated", m.index)

    def _on_long_press(self, gesture, x, y):
        m = self._measure_at(x, y)
        if m is not None:
            self.view.emit("measure-long-pressed", m.index)


class ScoreView(Gtk.Widget):
    """A carousel of pages that re-flows the music whenever its size changes.

    Portrait phones get one page per screen; wide windows get two side by side.
    """

    __gtype_name__ = "StaveScoreView"

    __gsignals__ = {
        "measure-activated": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "measure-long-pressed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "pages-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "zoom-preview": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    zoom = GObject.Property(type=int, default=100)   # percent of the automatic size
    ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 50, 200, 10

    # Verovio scale used on a ~400 px wide phone; bigger screens (tablets) get
    # proportionally bigger notes so the music reads well from a music stand.
    BASE_SCALE = 40
    follow = GObject.Property(type=bool, default=True)

    def __init__(self):
        super().__init__()
        self.score = None
        self.highlighted = frozenset()
        self.cursor = None
        self.loop_end = None
        self.loop_on = False
        self.ink = self.get_color()
        self.accent = _accent(self)
        self._pages = []
        self._per_spread = 1
        self._size = (0, 0)
        self._relayout_id = 0
        self.pinch_scale = 1.0
        self.pinch_center = (0.0, 0.0)

        self.carousel = Adw.Carousel(allow_scroll_wheel=True, allow_long_swipes=False,
                                     spacing=0, hexpand=True, vexpand=True)
        self.carousel.add_css_class("view")
        self.carousel.set_parent(self)
        self.carousel.connect("page-changed", lambda *a: self.emit("pages-changed"))

        sm = Adw.StyleManager.get_default()
        sm.connect("notify::dark", self._on_style_changed)
        if hasattr(sm.props, "accent_color"):
            sm.connect("notify::accent-color", self._on_style_changed)
        self.connect("notify::zoom", lambda *a: self._schedule_relayout(force=True))

        # Two-finger pinch. Capture phase so it wins over the carousel's swipe
        # as soon as a second finger touches the screen.
        pinch = Gtk.GestureZoom(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        pinch.connect("begin", self._on_pinch_begin)
        pinch.connect("scale-changed", self._on_pinch_scale)
        pinch.connect("end", self._on_pinch_end)
        pinch.connect("cancel", self._on_pinch_cancel)
        self.add_controller(pinch)

        # Ctrl + mouse wheel / touchpad scroll.
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                           propagation_phase=Gtk.PropagationPhase.CAPTURE)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

    def do_dispose(self):
        if self.carousel is not None:
            self.carousel.unparent()
            self.carousel = None

    def do_measure(self, orientation, for_size):
        return (0, 300, -1, -1)

    def do_size_allocate(self, width, height, baseline):
        self.carousel.allocate(width, height, baseline, None)
        if (width, height) != self._size:
            self._size = (width, height)
            self._schedule_relayout()

    # --------------------------------------------------------------- public

    def set_score(self, score):
        self.score = score
        self.highlighted = frozenset()
        self.cursor = score.measures[0] if score.measures else None
        self.loop_end = None
        self._schedule_relayout(force=True, delay=0)

    def selected_measures(self):
        if not self.loop_on or self.cursor is None or self.score is None:
            return []
        last = self.loop_end.index if self.loop_end is not None else self.cursor.index
        return self.score.measures[self.cursor.index:last + 1]

    def set_highlight(self, ids):
        ids = frozenset(ids)
        if ids != self.highlighted:
            self.highlighted = ids
            self._redraw_current()

    def set_marks(self, cursor, loop_end, loop_on):
        self.cursor, self.loop_end, self.loop_on = cursor, loop_end, loop_on
        for p in self._pages:
            p.queue_draw()

    def show_measure(self, measure, animate=True):
        if self.score is None or measure is None or not self._pages:
            return
        page = self.score.page_of_measure(measure)
        idx = (page - 1) // self._per_spread
        if idx != self.current_spread():
            child = self.carousel.get_nth_page(min(idx, self.carousel.get_n_pages() - 1))
            self.carousel.scroll_to(child, animate)

    def current_spread(self):
        return int(round(self.carousel.get_position()))

    def n_spreads(self):
        return self.carousel.get_n_pages()

    def page_label(self):
        if not self._pages:
            return ""
        first = self.current_spread() * self._per_spread + 1
        total = self.score.page_count
        if self._per_spread == 2 and first < total:
            return f"{first}–{first + 1} / {total}"
        return f"{first} / {total}"

    def set_zoom(self, value):
        value = int(round(max(self.ZOOM_MIN, min(self.ZOOM_MAX, value))))
        if value != self.zoom:
            self.zoom = value

    def zoom_in(self):
        self.set_zoom((self.zoom // self.ZOOM_STEP + 1) * self.ZOOM_STEP)

    def zoom_out(self):
        self.set_zoom(((self.zoom + self.ZOOM_STEP - 1) // self.ZOOM_STEP - 1) * self.ZOOM_STEP)

    def _on_pinch_begin(self, gesture, _sequence):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        ok, x, y = gesture.get_bounding_box_center()
        self.pinch_center = (x, y) if ok else (self.get_width() / 2, self.get_height() / 2)

    def _on_pinch_scale(self, gesture, scale):
        lo, hi = self.ZOOM_MIN / self.zoom, self.ZOOM_MAX / self.zoom
        self.pinch_scale = max(lo, min(hi, scale))
        self.emit("zoom-preview", int(round(self.zoom * self.pinch_scale)))
        self._redraw_current()

    def _on_pinch_end(self, gesture, _sequence):
        target = int(round(self.zoom * self.pinch_scale))
        if abs(target - self.zoom) >= 2:
            # Keep showing the scaled preview until the re-flowed pages replace it.
            self.set_zoom(target)
        else:
            self.pinch_scale = 1.0
            self._redraw_current()

    def _on_pinch_cancel(self, gesture, _sequence):
        self.pinch_scale = 1.0
        self._redraw_current()

    def _on_scroll(self, controller, dx, dy):
        if not controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            return False
        if dy < 0:
            self.zoom_in()
        elif dy > 0:
            self.zoom_out()
        return True

    def go(self, delta):
        n = self.carousel.get_n_pages()
        idx = max(0, min(n - 1, self.current_spread() + delta))
        if n:
            self.carousel.scroll_to(self.carousel.get_nth_page(idx), True)

    # -------------------------------------------------------------- private

    def _redraw_current(self):
        lo = self.current_spread() * self._per_spread
        for p in self._pages[max(0, lo - self._per_spread):lo + 2 * self._per_spread]:
            p.queue_draw()

    def _on_style_changed(self, *args):
        self.ink = self.get_color()
        self.accent = _accent(self)
        for p in self._pages:
            p._css_key = None
            p.queue_draw()

    def do_css_changed(self, change):
        Gtk.Widget.do_css_changed(self, change)
        GLib.idle_add(self._on_style_changed)

    def _schedule_relayout(self, force=False, delay=150):
        if force:
            self._force = True
        if self._relayout_id:
            GLib.source_remove(self._relayout_id)
        self._relayout_id = GLib.timeout_add(delay, self._relayout)

    def _relayout(self):
        self._relayout_id = 0
        if self.score is None:
            return GLib.SOURCE_REMOVE
        w, h = self._size
        if w < 50 or h < 50:
            return GLib.SOURCE_REMOVE
        per_spread = 2 if (w > h * 1.25 and w >= 900) else 1
        anchor = self._anchor_measure()
        changed = self.score.layout(w / per_spread, h, self._scale(w / per_spread, h))
        if per_spread == 2 and self.score.page_count == 1:
            # Everything fits on one page: use the whole width instead.
            per_spread = 1
            changed = self.score.layout(w, h, self._scale(w, h)) or changed
        if not changed and per_spread == self._per_spread and self._pages and not getattr(self, "_force", False):
            return GLib.SOURCE_REMOVE
        self._force = False
        self._per_spread = per_spread
        self.pinch_scale = 1.0

        while self.carousel.get_n_pages():
            self.carousel.remove(self.carousel.get_nth_page(0))
        self._pages = []
        for first in range(1, self.score.page_count + 1, per_spread):
            box = Gtk.Box(homogeneous=True, hexpand=True, vexpand=True)
            for p in range(first, min(first + per_spread, self.score.page_count + 1)):
                page = ScorePage(self, p)
                self._pages.append(page)
                box.append(page)
            if per_spread == 2 and first + 1 > self.score.page_count:
                box.append(Gtk.Box())   # keep the last single page at half width
            self.carousel.append(box)
        if anchor is not None:
            GLib.idle_add(lambda: (self.show_measure(anchor, animate=False), False)[1])
        self.emit("pages-changed")
        return GLib.SOURCE_REMOVE

    def _scale(self, page_w, page_h):
        # Geometric mean of the page size, relative to a phone page (420 × 720).
        screen = max(1.0, min(1.8, (page_w * page_h / (420 * 720)) ** 0.5))
        return self.BASE_SCALE * screen * self.zoom / 100

    def _anchor_measure(self):
        """The bar to keep on screen across a re-layout."""
        if not self._pages or self.score is None:
            return self.cursor
        if self.highlighted and self.cursor is not None:
            return self.cursor
        first_page = self.current_spread() * self._per_spread + 1
        for m in self.score.measures:
            if self.score.page_of_measure(m) == first_page:
                return m
        return self.cursor
