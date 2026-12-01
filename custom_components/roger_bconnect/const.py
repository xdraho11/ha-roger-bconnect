"""Constants for Roger BConnect."""

from datetime import timedelta

DOMAIN = "roger_bconnect"
MANUFACTURER = "Roger Technology"

CONF_PIN = "pin"

SCAN_INTERVAL_IDLE = timedelta(seconds=5)
SCAN_INTERVAL_MOVING = timedelta(seconds=1)
DEVICE_INFO_REFRESH = timedelta(minutes=1)
EVENTS_REFRESH = timedelta(seconds=10)

# Fired on the HA bus for every new controller log entry (needs PIN).
EVENT_TYPE = f"{DOMAIN}_event"

# Position drive (OPEN/CLOSE + STOP at target step).
MOVE_POLL_SECONDS = 0.5
MOVE_TIMEOUT_SECONDS = 150  # full stroke ~95 s
MOVE_START_GRACE_SECONDS = 3  # gate starts moving within ~0.6 s

# Consecutive admin login rejections before Home Assistant asks for a new PIN.
AUTH_FAILURES_BEFORE_REAUTH = 3
