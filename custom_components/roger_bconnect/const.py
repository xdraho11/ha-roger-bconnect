"""Constants for Roger BConnect."""

from datetime import timedelta

DOMAIN = "roger_bconnect"
MANUFACTURER = "Roger Technology"

CONF_PIN = "pin"

SCAN_INTERVAL_IDLE = timedelta(seconds=5)
SCAN_INTERVAL_MOVING = timedelta(seconds=1)
DEVICE_INFO_REFRESH = timedelta(minutes=1)
# Log entries carry no timestamp: the read interval is the time resolution of
# passages. Slightly under SCAN_INTERVAL_IDLE so every idle poll reads the log.
EVENTS_REFRESH = timedelta(seconds=4.5)

# Fired on the HA bus for every new controller log entry (needs PIN). Routine
# photocell / limit switch activations go to EVENT_TYPE_ROUTINE (not in the logbook).
EVENT_TYPE = f"{DOMAIN}_event"
EVENT_TYPE_ROUTINE = f"{DOMAIN}_routine_event"

# Dispatcher signal (format with entry_id): photocell interrupted in one log read.
SIGNAL_PASSAGE = f"{DOMAIN}_passage_{{}}"

# Position drive (OPEN/CLOSE + STOP at target step).
MOVE_POLL_SECONDS = 0.5
MOVE_TIMEOUT_SECONDS = 150  # full stroke ~95 s
MOVE_START_GRACE_SECONDS = 3  # gate starts moving within ~0.6 s

# Consecutive admin login rejections before Home Assistant asks for a new PIN.
AUTH_FAILURES_BEFORE_REAUTH = 3
