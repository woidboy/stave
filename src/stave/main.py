# main.py - application entry point
#
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import sys
from gettext import gettext as _

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

from .settings import Settings
from .window import StaveWindow

APP_ID = "io.github.woidboy.Stave"
VERSION = "0.1.0"


class StaveApplication(Adw.Application):
    def __init__(self, datadir):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.datadir = datadir
        self.settings = Settings()
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("window.close", ["<Control>w"])

        for name, cb in (("about", self._on_about), ("quit", lambda *a: self.quit())):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", cb)
            self.add_action(action)

    def do_startup(self):
        Adw.Application.do_startup(self)
        # Lets an uninstalled checkout find its own icons.
        icons = os.path.join(self.datadir, "icons", "hicolor")
        if os.path.isdir(icons):
            from gi.repository import Gdk
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            for sub in ("scalable/apps", "symbolic/apps"):
                theme.add_search_path(os.path.join(icons, sub))

    def _window(self):
        win = self.get_active_window()
        if win is None:
            win = StaveWindow(self, self.settings)
        return win

    def do_activate(self):
        self._window().present()

    def do_open(self, files, n_files, hint):
        win = self._window()
        win.present()
        if files:
            win.load(files[0].get_path())

    def _on_about(self, *_args):
        about = Adw.AboutDialog(
            application_name=_("Stave"),
            application_icon=APP_ID,
            developer_name="woidboy",
            version=VERSION,
            comments=_("Read MusicXML scores and play along on your phone"),
            website="https://github.com/woidboy/stave",
            issue_url="https://github.com/woidboy/stave/issues",
            license_type=Gtk.License.GPL_3_0,
        )
        about.add_credit_section(_("Music Engraving"), ["Verovio https://www.verovio.org"])
        about.add_credit_section(_("Created With"), ["Claude by Anthropic https://claude.ai"])
        about.present(self.get_active_window())


def main(datadir):
    app = StaveApplication(datadir)
    return app.run(sys.argv)
