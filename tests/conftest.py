import os
import tempfile

# The app's data folder (logs, maps, the VPX kit) is read when its modules
# load, so point it away from the user's own before any test imports them.
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="spike2-vpx-tests-")
