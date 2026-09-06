"""
DEPRECATED — do not run.

This script used to regenerate src/components/Map3D.jsx and OverlayUI.jsx from
inline string templates. Those templates were stale and contained the bugs that
caused the frontend to white-screen (locations.find is not a function, the
"_bounds" phantom vehicle, the always-zero Avg Delay KPI).

The components are now maintained directly in src/components/ and tracked in git.
Running this script would silently revert those fixes, so it now no-ops.

To restore a component, use git instead, e.g.:
    git checkout -- src/components/Map3D.jsx
"""

import sys

print(__doc__)
sys.exit(1)
