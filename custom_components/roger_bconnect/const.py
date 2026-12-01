"""Constants for Roger BConnect."""

from datetime import timedelta

DOMAIN = "roger_bconnect"
MANUFACTURER = "Roger Technology"

CONF_PIN = "pin"

SCAN_INTERVAL_IDLE = timedelta(seconds=5)
SCAN_INTERVAL_MOVING = timedelta(seconds=1)
DEVICE_INFO_REFRESH = timedelta(minutes=1)
EVENTS_REFRESH = timedelta(seconds=30)
