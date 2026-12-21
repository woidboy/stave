project('stave', 'c',
  version: '0.1.0',
  meson_version: '>= 1.0.0',
  license: 'GPL-3.0-or-later',
  default_options: ['warning_level=2', 'c_std=gnu11', 'buildtype=release'],
)

app_id = 'io.github.woidboy.Stave'
python = import('python').find_installation('python3')
gnome = import('gnome')

prefix = get_option('prefix')
pkgdatadir = prefix / get_option('datadir') / meson.project_name()
pkglibdir = prefix / get_option('libdir') / meson.project_name()

subdir('src')
subdir('data')

gnome.post_install(gtk_update_icon_cache: true, update_desktop_database: true)
