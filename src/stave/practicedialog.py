# practicedialog.py - the "Practice" sheet: tempo, metronome, parts, view
#
# SPDX-License-Identifier: GPL-3.0-or-later

from gettext import gettext as _

from gi.repository import Adw, Gtk


class PracticeDialog(Adw.PreferencesDialog):
    """Shown as a bottom sheet on phones, as a floating dialog on wider screens."""

    __gtype_name__ = "StavePracticeDialog"

    def __init__(self, window):
        super().__init__(title=_("Practice"), search_enabled=False)
        practice, view, score = window.practice, window.view, window.score
        self.set_content_height(640)

        page = Adw.PreferencesPage()
        self.add(page)

        # Tempo
        tempo = Adw.PreferencesGroup(title=_("Tempo"))
        page.add(tempo)
        speed = Adw.SpinRow.new_with_range(25, 200, 5)
        speed.set_title(_("Speed"))
        speed.set_subtitle(_("Percent of the written tempo"))
        speed.set_value(round(practice.tempo * 100))
        speed.connect("notify::value", lambda r, _p: window.set_tempo(r.get_value() / 100))
        tempo.add(speed)

        # Metronome
        metro = Adw.PreferencesGroup(title=_("Metronome"))
        page.add(metro)
        click = Adw.SwitchRow(title=_("Click on Every Beat"))
        practice.bind_property("metronome", click, "active", _bidi())
        metro.add(click)
        countin = Adw.SwitchRow(title=_("Count-In"), subtitle=_("One bar of clicks before playing"))
        practice.bind_property("count-in", countin, "active", _bidi())
        metro.add(countin)
        vol = Adw.SpinRow.new_with_range(0, 100, 10)
        vol.set_title(_("Click Volume"))
        vol.set_value(round(practice.click_volume * 100))
        vol.connect("notify::value", lambda r, _p: setattr(practice.props, "click_volume", r.get_value() / 100))
        metro.add(vol)

        # Parts
        if score is not None and score.info.staves:
            parts = Adw.PreferencesGroup(title=_("Parts"),
                                         description=_("Turn off your own part to play along with the rest"))
            page.add(parts)
            for staff in score.info.staves:
                row = Adw.SwitchRow(title=staff.label, active=staff.n not in practice.muted)
                row.connect("notify::active",
                            lambda r, _p, n=staff.n: practice.set_staff_muted(n, not r.get_active()))
                parts.add(row)

        # Number fields work with their +/− buttons only, so opening the sheet
        # never pops up the on-screen keyboard on phones.
        for row in (speed, vol):
            row.set_editable(False)

        # Display
        display = Adw.PreferencesGroup(title=_("Display"))
        page.add(display)
        zoom = Adw.SpinRow.new_with_range(view.ZOOM_MIN, view.ZOOM_MAX, view.ZOOM_STEP)
        zoom.set_title(_("Notation Size"))
        zoom.set_subtitle(_("Percent; you can also pinch the score with two fingers"))
        zoom.set_value(view.zoom)
        zoom.connect("notify::value", lambda r, _p: view.set_zoom(r.get_value()))
        zoom.set_editable(False)
        display.add(zoom)
        follow = Adw.SwitchRow(title=_("Turn Pages Automatically"))
        view.bind_property("follow", follow, "active", _bidi())
        display.add(follow)


def _bidi():
    from gi.repository import GObject
    return GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
