"""Constants for the Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB component."""

DOMAIN = "deltasol"
DEFAULT_NAME = "Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB"
DEFAULT_TIMEOUT = 60

DEFAULT_SCAN_INTERVAL = 300
DEFAULT_HTTP_MINIMUM_INTERVAL = 0
MIN_SCAN_INTERVAL = 5

DEFAULT_PORT = 80
DEFAULT_USERNAME = "admin"

CONF_VBUS_PASSWORD = "vbus_password"
CONF_KEEP_CONNECTED = "keep_connected"
CONF_VBUS_PERFORMANCE = "periodic_vbus_performance_test"
CONF_AUTOMATIC_TIMING = "automatic_timing"

CONF_DASHBOARD = "enable_dashboard"
CONF_ENGINEERING = "show_engineering"

# Zero selects the measured policy (or its existing conservative default).
VBUS_TIMING_LIMITS = {
    "vbus_minimum_cooldown": (1.5, 5),
    "vbus_background_gap": (1.5, 60),
    "vbus_idle_timeout": (2, 60),
    "operational_refresh_interval": (5, 300),
}


def timing_overrides(options):
    """Normalize legacy or invalid stored options without weakening safety."""
    return {
        key: value if type(value) in (int, float) and low <= value <= high else 0
        for key, (low, high) in VBUS_TIMING_LIMITS.items()
        for value in (options.get(key, 0),)
    }
