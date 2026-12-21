libm = meson.get_compiler('c').find_library('m', required: false)

shared_module('stave-synth', 'synth/stave-synth.c',
  name_prefix: 'lib',
  dependencies: libm,
  install: true,
  install_dir: pkglibdir,
)

install_subdir('stave', install_dir: pkgdatadir, exclude_directories: ['__pycache__'])

conf = configuration_data()
conf.set('PYTHON', python.full_path())
conf.set('PKGDATADIR', pkgdatadir)
conf.set('PKGLIBDIR', pkglibdir)
configure_file(
  input: 'stave.in',
  output: 'stave',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)
