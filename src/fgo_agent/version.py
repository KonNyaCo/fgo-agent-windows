"""Single source of truth for the app version.

Version scheme: BASE_VERSION (X.Y.Z) + MODIFIED_AT (YYYYMMDD-HHMM).
- X: big/incompatible change
- Y: big feature addition
- Z: small feature addition
- MODIFIED_AT: refresh for small fixes; keep X.Y.Z unchanged when only the time changes.
"""

APP_NAME = "fgo-agent"
BASE_VERSION = "0.8.0"
MODIFIED_AT = "20261227-0302"
APP_VERSION = f"{BASE_VERSION}.{MODIFIED_AT}"
