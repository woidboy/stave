# window.py - main window
#
# SPDX-License-Identifier: GPL-3.0-or-later

import os
from gettext import gettext as _

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .playback import Practice
from .practicedialog import PracticeDialog
from .score import SUPPORTED_SUFFIXES, Score, ScoreError
from .scoreview import ScoreView


class StaveWindow(Adw.ApplicationWindow):
    __gtype_name__ = "StaveWindow"

    def __init__(self, app, settings):
        super().__init__(application=app, default_width=400, default_height=760,
                         width_request=360, height_request=294)
        self.settings = settings
        self.score = None
        self._inhibit_cookie = 0
        self._last_measure = None

        self.practice = Practice()
        self.practice.props.tempo = settings["tempo"] / 100
        self.practice.props.metronome = settings["metronome"]
        self.practice.props.count_in = settings["count-in"]
        self.practice.props.click_volume = settings["click-volume"] / 100
        self.practice.connect("position", self._on_position)
        self.practice.connect("notify::state", self._on_state)
        self.practice.connect("notify::loop", lambda *a: self._sync_marks())
        self.practice.connect("notify::tempo", lambda *a: self._sync_tempo_label())
        self.practice.connect("error", lambda _p, msg: self.toast(_("Playback failed: {}").format(msg)))

        self._build_ui()
        self._add_actions()
        self.connect("close-request", self._on_close)

    # ------------------------------------------------------------------- UI

    def _build_ui(self):
        toolbar_view = Adw.ToolbarView(top_bar_style=Adw.ToolbarStyle.FLAT,
                                       bottom_bar_style=Adw.ToolbarStyle.RAISED)
        self.set_content(toolbar_view)

        # Header
        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title=_("Stave"))
        header.set_title_widget(self.title)
        open_btn = Gtk.Button(icon_name="document-open-symbolic", tooltip_text=_("Open Score"),
                              action_name="win.open")
        header.pack_start(open_btn)
        menu = Gio.Menu()
        section = Gio.Menu()
        section.append(_("_Open Score…"), "win.open")
        section.append(_("Open _Sample"), "win.open-sample")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append(_("Zoom _In"), "win.zoom-in")
        section.append(_("Zoom _Out"), "win.zoom-out")
        section.append(_("_Reset Zoom"), "win.zoom-reset")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append(_("_Practice Settings"), "win.practice-settings")
        section.append(_("_About Stave"), "app.about")
        menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       primary=True, tooltip_text=_("Main Menu")))
        toolbar_view.add_top_bar(header)

        # Content: empty state or score
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        status = Adw.StatusPage(icon_name="io.github.woidboy.Stave-symbolic",
                                title=_("Play Along"),
                                description=_("Open a MusicXML score to read it and play along"))
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        b = Gtk.Button(label=_("_Open Score…"), use_underline=True, action_name="win.open")
        b.add_css_class("pill")
        b.add_css_class("suggested-action")
        buttons.append(b)
        b = Gtk.Button(label=_("Try a _Sample"), use_underline=True, action_name="win.open-sample")
        b.add_css_class("pill")
        buttons.append(b)
        status.set_child(buttons)
        self.stack.add_named(status, "empty")

        self.view = ScoreView()
        self.view.props.zoom = self.settings["zoom"]
        self.view.props.follow = self.settings["follow"]
        self.view.connect("measure-activated", self._on_measure_tap)
        self.view.connect("measure-long-pressed", self._on_measure_long_press)
        self.view.connect("pages-changed", lambda *a: self._sync_position_label())
        score_overlay = Gtk.Overlay(child=self.view)
        self.zoom_label = Gtk.Label(margin_start=20, margin_end=20, margin_top=10, margin_bottom=10)
        self.zoom_label.add_css_class("title-2")
        self.zoom_label.add_css_class("numeric")
        self.zoom_osd = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                                visible=False, can_target=False)
        self.zoom_osd.add_css_class("osd")
        self.zoom_osd.add_css_class("toolbar")
        self.zoom_osd.append(self.zoom_label)
        score_overlay.add_overlay(self.zoom_osd)
        self._osd_timeout = 0
        self.view.connect("zoom-preview", lambda _v, z: self._show_zoom(z))
        self.view.connect("notify::zoom", lambda v, _p: self._show_zoom(v.zoom))
        self.stack.add_named(score_overlay, "score")
        # Toasts sit over the music only, never over the transport buttons.
        self.toasts = Adw.ToastOverlay(child=self.stack)
        toolbar_view.set_content(self.toasts)

        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop.connect("drop", lambda _t, f, _x, _y: (self.load(f.get_path()), True)[1])
        self.stack.add_controller(drop)

        # Transport bar – sized for thumbs on a 360 px wide phone
        self.transport = Gtk.CenterBox(margin_start=6, margin_end=6, margin_top=6, margin_bottom=6)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER,
                         width_request=64)
        self.bar_label = Gtk.Label(xalign=0)
        self.bar_label.add_css_class("heading")
        self.bar_label.add_css_class("numeric")
        self.page_label = Gtk.Label(xalign=0)
        self.page_label.add_css_class("caption")
        self.page_label.add_css_class("dim-label")
        self.page_label.add_css_class("numeric")
        labels.append(self.bar_label)
        labels.append(self.page_label)
        self.transport.set_start_widget(labels)

        center = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
        rewind = Gtk.Button(icon_name="media-skip-backward-symbolic", action_name="win.rewind",
                            tooltip_text=_("Back to Start"), valign=Gtk.Align.CENTER)
        rewind.add_css_class("circular")
        rewind.add_css_class("flat")
        center.append(rewind)
        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic",
                                      action_name="win.play-pause", tooltip_text=_("Play"),
                                      width_request=56, height_request=56)
        self.play_button.add_css_class("circular")
        self.play_button.add_css_class("suggested-action")
        center.append(self.play_button)
        self.loop_button = Gtk.ToggleButton(icon_name="media-playlist-repeat-symbolic",
                                            tooltip_text=_("Loop (long-press a bar to set the end)"),
                                            valign=Gtk.Align.CENTER)
        self.loop_button.add_css_class("circular")
        self.loop_button.add_css_class("flat")
        self.practice.bind_property("loop", self.loop_button, "active", _bidi())
        center.append(self.loop_button)
        self.transport.set_center_widget(center)

        end = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER)
        self.metro_button = Gtk.ToggleButton(icon_name="io.github.woidboy.Stave-metronome-symbolic",
                                             tooltip_text=_("Metronome"))
        self.metro_button.add_css_class("flat")
        self.practice.bind_property("metronome", self.metro_button, "active", _bidi())
        end.append(self.metro_button)
        self.tempo_button = Gtk.Button(action_name="win.practice-settings", tooltip_text=_("Tempo and Parts"))
        self.tempo_button.add_css_class("flat")
        self.tempo_button.add_css_class("numeric")
        end.append(self.tempo_button)
        self.transport.set_end_widget(end)

        toolbar_view.add_bottom_bar(self.transport)
        self.transport.set_sensitive(False)
        self._sync_tempo_label()

    def _add_actions(self):
        def add(name, cb, accels=()):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *a: cb())
            self.add_action(action)
            if accels:
                self.get_application().set_accels_for_action(f"win.{name}", list(accels))
            return action

        add("open", self.open_dialog, ["<Control>o"])
        add("open-sample", self.open_sample)
        self._score_actions = [
            add("play-pause", self.practice.toggle, ["space", "AudioPlay"]),
            add("rewind", self.rewind, ["Home"]),
            add("next-page", lambda: self.view.go(1), ["Page_Down", "Right"]),
            add("prev-page", lambda: self.view.go(-1), ["Page_Up", "Left"]),
            add("practice-settings", self.show_practice_dialog, ["<Control>comma"]),
            add("zoom-in", self.view.zoom_in, ["<Control>plus", "<Control>equal", "<Control>KP_Add", "ZoomIn"]),
            add("zoom-out", self.view.zoom_out, ["<Control>minus", "<Control>KP_Subtract", "ZoomOut"]),
            add("zoom-reset", lambda: self.view.set_zoom(100), ["<Control>0", "<Control>KP_0"]),
            add("toggle-loop", lambda: self.practice.set_property("loop", not self.practice.loop), ["l"]),
            add("toggle-metronome", lambda: self.practice.set_property("metronome", not self.practice.metronome), ["m"]),
        ]
        for a in self._score_actions:
            a.set_enabled(False)

    # --------------------------------------------------------------- files

    def open_dialog(self):
        flt = Gtk.FileFilter(name=_("Scores"))
        for suffix in SUPPORTED_SUFFIXES:
            flt.add_suffix(suffix.lstrip("."))
        flt.add_mime_type("application/vnd.recordare.musicxml+xml")
        flt.add_mime_type("application/vnd.recordare.musicxml")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dialog = Gtk.FileDialog(title=_("Open Score"), filters=filters, default_filter=flt)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            if f is not None:
                self.load(f.get_path())

        dialog.open(self, None, done)

    def open_sample(self):
        self.load(os.path.join(self.get_application().datadir, "samples", "ode-to-joy.musicxml"))

    def load(self, path):
        if not path:
            return
        score = Score()
        try:
            score.load(path)
        except Exception as e:  # never fail silently on a bad file
            self.toast(_("Could not open “{}”: {}").format(os.path.basename(path), e))
            return
        self.score = score
        self.practice.set_score(score)
        self.view.set_score(score)
        self.title.set_title(score.info.title or os.path.basename(path))
        self.title.set_subtitle(score.info.composer)
        self.stack.set_visible_child_name("score")
        self.transport.set_sensitive(True)
        for a in self._score_actions:
            a.set_enabled(True)
        self._last_measure = None
        self._sync_marks()
        self._sync_position_label()

    # ------------------------------------------------------------ playback

    def rewind(self):
        if self.score is None:
            return
        first = self.score.measures[0]
        self.practice.loop_end = None
        self.practice.set_cursor(first)
        self._sync_marks()
        self.view.show_measure(first)
        self._sync_position_label()

    def set_tempo(self, factor):
        self.practice.props.tempo = factor

    def show_practice_dialog(self):
        dialog = PracticeDialog(self)
        dialog.present(self)
        # Start with nothing focused rather than the Speed field.
        GLib.timeout_add(300, lambda: (dialog.set_focus(None), False)[1])

    def _on_measure_tap(self, _view, index):
        m = self.score.measures[index]
        self.practice.set_cursor(m)
        self._sync_marks()
        if self.practice.state == "stopped":
            self._sync_position_label()

    def _on_measure_long_press(self, _view, index):
        m = self.score.measures[index]
        self.practice.set_loop_end(m)
        self._sync_marks()
        a, b = self.practice.cursor.number, self.practice.loop_end.number
        self.toast(_("Looping bar {}").format(a) if a == b else _("Looping bars {}–{}").format(a, b))
        if self.practice.state != "stopped":
            self.practice.set_cursor(self.practice.cursor)

    def _sync_marks(self):
        self.view.set_marks(self.practice.cursor, self.practice.loop_end, self.practice.loop)

    def _sync_tempo_label(self):
        self.tempo_button.set_label(f"{round(self.practice.tempo * 100)} %")

    def _on_position(self, _practice, pos):
        if pos < 0:
            self.view.set_highlight(())
            self.bar_label.set_label(_("Count {}").format(int(-pos)))
            return
        self.view.set_highlight(self.score.active_notes(pos))
        m = self.score.measure_at(pos)
        if m is not self._last_measure:
            self._last_measure = m
            if self.view.follow:
                self.view.show_measure(m)
            self.bar_label.set_label(_("Bar {}").format(m.number))
            self.page_label.set_label(self.view.page_label())

    def _on_state(self, *_args):
        state = self.practice.state
        playing = state in ("playing", "preparing")
        self.play_button.set_icon_name("media-playback-pause-symbolic" if playing
                                       else "media-playback-start-symbolic")
        self.play_button.set_tooltip_text(_("Pause") if playing else _("Play"))
        app = self.get_application()
        if playing and not self._inhibit_cookie:
            self._inhibit_cookie = app.inhibit(self, Gtk.ApplicationInhibitFlags.IDLE, _("Playing music"))
        elif not playing and self._inhibit_cookie:
            app.uninhibit(self._inhibit_cookie)
            self._inhibit_cookie = 0
        if state == "stopped":
            self.view.set_highlight(())
            self._last_measure = None
            self._sync_position_label()

    def _sync_position_label(self):
        if self.score is None:
            return
        if self.practice.state == "stopped" and self.practice.cursor is not None:
            self.bar_label.set_label(_("Bar {}").format(self.practice.cursor.number))
        self.page_label.set_label(self.view.page_label())

    # ---------------------------------------------------------------- misc

    def _show_zoom(self, percent):
        """Briefly show the notation size in the middle of the score."""
        self.zoom_label.set_label(f"{percent} %")
        self.zoom_osd.set_visible(True)
        if self._osd_timeout:
            GLib.source_remove(self._osd_timeout)

        def hide():
            self.zoom_osd.set_visible(False)
            self._osd_timeout = 0
            return GLib.SOURCE_REMOVE

        self._osd_timeout = GLib.timeout_add(900, hide)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=3))

    def _on_close(self, *_args):
        s = self.settings
        s["tempo"] = round(self.practice.tempo * 100)
        s["metronome"] = self.practice.metronome
        s["count-in"] = self.practice.count_in
        s["click-volume"] = round(self.practice.click_volume * 100)
        s["zoom"] = self.view.zoom
        s["follow"] = self.view.follow
        s.save()
        self.practice.cleanup()
        return False


def _bidi():
    from gi.repository import GObject
    return GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
