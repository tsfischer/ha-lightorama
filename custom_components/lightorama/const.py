"""Constants for the Light-O-Rama integration."""

from datetime import timedelta

DOMAIN = "lightorama"

# The Control Panel is on the LAN and the status call is cheap, so poll often
# enough that "current sequence" feels live on a dashboard.
SCAN_INTERVAL = timedelta(seconds=5)

# Request timeout for a single REST call.
REQUEST_TIMEOUT = 10

# How many entries to expose in list-style attributes.
MAX_LIST_ATTRIBUTE = 25
MAX_UPCOMING_SHOWS_ATTRIBUTE = 7
