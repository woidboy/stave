# Run from a checkout:  python3 -m stave   (with src/ on PYTHONPATH)
import os
import sys

from .main import main

here = os.path.dirname(os.path.abspath(__file__))
datadir = os.environ.get("STAVE_DATADIR", os.path.join(here, "..", "..", "data"))
sys.exit(main(os.path.abspath(datadir)))
