"""Constants for the Light-O-Rama integration."""

from datetime import timedelta

DOMAIN = "lightorama"

# Default display name (a "Display" = everything one Control Panel runs).
DEFAULT_NAME = "Light-O-Rama"

# The Control Panel is on the LAN and the status call is cheap, so poll often
# enough that "current sequence" feels live on a dashboard.
SCAN_INTERVAL = timedelta(seconds=5)

# After a command, re-check status at these offsets (seconds). The real
# Control Panel applies commands a moment after acknowledging them.
FOLLOW_UP_REFRESH_SECONDS = (1.0, 2.0, 4.0)

# Request timeout for a single REST call.
REQUEST_TIMEOUT = 10

# How many entries to expose in list-style attributes.
MAX_LIST_ATTRIBUTE = 25
MAX_UPCOMING_SHOWS_ATTRIBUTE = 7

# Options (Settings > Devices & services > Light-O-Rama > Configure).
CONF_PIN = "pin"  # blank = unlocking needs no PIN
CONF_RELOCK_SECONDS = "relock_seconds"
DEFAULT_RELOCK_SECONDS = 120
MIN_RELOCK_SECONDS = 10
MAX_RELOCK_SECONDS = 3600
