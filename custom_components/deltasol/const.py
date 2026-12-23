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
CONF_VBUS_COMMAND_ONLY = "vbus_command_only_test"
CONF_VBUS_MAX_LOAD = "vbus_maximum_load"
CONF_VBUS_OPERATIONAL_MINIMUM = "vbus_operational_minimum_seconds"
CONF_STATIC_REFRESH = "static_refresh_seconds"
CONF_STRUCTURAL_REFRESH = "structural_refresh_seconds"
CONF_PERFORMANCE_DAYS = "performance_recalibration_days"
CONF_HTTP_PACKET_FRESHNESS = "http_packet_freshness_seconds"

# (default, minimum, maximum). Automatic eligibility is independent of the default.
TIMING_OPTIONS = {
    CONF_VBUS_OPERATIONAL_MINIMUM: (15, 5, 3600),
    CONF_STATIC_REFRESH: (60, 30, 86400),
    CONF_STRUCTURAL_REFRESH: (900, 60, 86400),
    CONF_PERFORMANCE_DAYS: (7, 1, 30),
    CONF_HTTP_PACKET_FRESHNESS: (0, 10, 3600),
}


AUTOMATIC_TIMING_OPTIONS = frozenset(
    {CONF_VBUS_OPERATIONAL_MINIMUM, CONF_HTTP_PACKET_FRESHNESS}
)


def timing_option(options, key):
    """Read a validated per-entry scheduling preference, never a transport override."""
    default, minimum, maximum = TIMING_OPTIONS[key]
    value = options.get(key, default)
    if type(value) is int and (
        (value == 0 and key in AUTOMATIC_TIMING_OPTIONS)
        or minimum <= value <= maximum
    ):
        return value
    return default


CONF_DASHBOARD = "enable_dashboard"
CONF_ENGINEERING = "show_engineering"

# Zero selects automatic load management. Explicit limits only restrict
# ordinary/background work, never necessary control verification or recovery.
VBUS_LOAD_LIMITS = (0, 10, 20, 30, 50)
_OBSOLETE_TIMING_OPTIONS = frozenset(
    {
        "automatic_timing",
        "vbus_minimum_cooldown",
        "vbus_background_gap",
        "vbus_idle_timeout",
        "operational_refresh_interval",
    }
)


def communication_options(options):
    """Normalize stored preferences without materializing absent defaults."""
    result = {
        key: value
        for key, value in options.items()
        if key not in _OBSOLETE_TIMING_OPTIONS
    }
    if CONF_VBUS_MAX_LOAD in result:
        limit = result[CONF_VBUS_MAX_LOAD]
        if type(limit) is not int or limit not in VBUS_LOAD_LIMITS:
            result[CONF_VBUS_MAX_LOAD] = 0
    for key in TIMING_OPTIONS.keys() & result.keys():
        result[key] = timing_option(result, key)
    return result
