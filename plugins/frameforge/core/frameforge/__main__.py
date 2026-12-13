"""python -m frameforge --mock   : run the panel without Resolve or Blender (offline mock models)."""
import sys

from . import server
from .core import App
from .host import MockHost

if __name__ == "__main__":
    app = App(MockHost(), mock="--mock" in sys.argv)
    print(server.serve(app, open_browser="--no-browser" not in sys.argv), flush=True)
    server.run_blocking(app)
