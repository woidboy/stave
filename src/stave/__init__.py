# The verovio wheel bundles its own HarfBuzz and exports its symbols. If GTK
# (which loads the system HarfBuzz) is imported first, verovio binds to the
# wrong library and crashes while rendering. Importing it here, before any
# submodule pulls in gi, makes it bind to its own copy.
import verovio  # noqa: F401
