"""Constants of the BamBuddy integration."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "bambuddy"

# Entry data (version 2) and options.
CONF_URL = "url"
CONF_API_KEY = "api_key"
CONF_VERIFY_SSL = "verify_ssl"
CONF_PRINTERS = "printers"
# Configure -> Settings -> Live updates, in the options beside the printers.
CONF_LIVE_UPDATES = "live_updates"
CONF_PUSH_GAP = "push_gap"
CONF_PRINTER_ID = "printer_id"
CONF_PRINTER_NAME = "printer_name"
# The printer's serial number: what the entry knows it by.
CONF_SERIAL = "serial_number"

# What the integration needs of an API key, by the key's toggle in
# BamBuddy (Settings -> API Keys): every permission its calls need under each
# (BamBuddy's core/auth.py _APIKEY_SCOPE_BY_PERMISSION; the routes'
# RequirePermissionIfAuthEnabled). A toggle counts only with all of them --
# one missing is what the key's owner may not do.
REQUIRED_SCOPES: dict[str, frozenset[str]] = {
    "read_status": frozenset(
        {
            "printers:read",
            "camera:view",
            "stats:read",
            "system:read",
            "firmware:read",
            "smart_plugs:read",
            "maintenance:read",
            "kprofiles:read",
        }
    ),
    "control_printer": frozenset({"printers:control", "printers:clear_plate", "printers:ams_rfid", "smart_plugs:control"}),
    "manage_maintenance": frozenset({"maintenance:update"}),
}
# What a key may have beyond REQUIRED_SCOPES, and what then works: the live
# connection (websocket:connect) and BamBuddy's spool inventory -- shown with
# the three reads, assigned with inventory:update (Manage Inventory, #21). None
# of them is needed: a key without one gets no reauth and no repair.
# Manage Inventory: spools may be assigned to slots.
MANAGE_INVENTORY = "inventory:update"
# Manage Queue: release, pin, reorder and cancel jobs of BamBuddy's print queue (its reads need the
# owner's queue:read_all and archives:read_all on BamBuddy 1.2.5.7).
MANAGE_QUEUE = "queue:update_all"
OPTIONAL_PERMISSIONS = frozenset(
    {
        "websocket:connect",
        "inventory:read",
        "inventory:view_assignments",
        "filaments:read",
        MANAGE_INVENTORY,
        "queue:read_all",
        "archives:read_all",
        MANAGE_QUEUE,
    }
)

# How often the running entry checks its key; how soon again after no answer.
KEY_CHECK_INTERVAL = timedelta(minutes=10)
KEY_RETRY_DELAY = timedelta(minutes=1)

# The first BamBuddy that tells an API key its real permissions (before, a
# key heard it held all of them), reports HMS severities as Bambu's alert
# levels and AMS humidity in percent.
MIN_BAMBUDDY_VERSION = "1.2.5.7"

# The printer's live status; BamBuddy's own figures; update checks, which
# ask GitHub and Bambu Lab each time.
PRINTER_INTERVAL = timedelta(seconds=10)
INSTANCE_INTERVAL = timedelta(seconds=60)
# For the system information BamBuddy walks through its whole archive.
SYSTEM_INTERVAL = timedelta(minutes=5)
UPDATE_INTERVAL = timedelta(hours=6)
# BamBuddy's spool inventory: once a minute, and at once (at most once a
# second) when BamBuddy tells of a spool or a slot's spool.
INVENTORY_INTERVAL = timedelta(seconds=60)
# The note BamBuddy keeps with a maintenance reset made here (its history shows it).
MAINTENANCE_NOTE = "Reset from Home Assistant"
INVENTORY_PUSH_COOLDOWN = 1.0
# BamBuddy's print queue: once a minute, at a print's start and end, and
# once more after a release, when BamBuddy's scheduler (every 30 s) had its pass.
QUEUE_INTERVAL = timedelta(seconds=60)
QUEUE_AFTER_RELEASE = 35.0
# A check that failed is asked again sooner.
UPDATE_RETRY_INTERVAL = timedelta(minutes=15)
# BamBuddy's name and details of a printer and its AMS names change slowly:
# read once a minute, not with every status.
MINUTELY_INTERVAL = 60.0
# Maintenance and the print hours: every ten minutes (and after a print) --
# a read can write to BamBuddy's database.
MAINTENANCE_INTERVAL = 600.0
# How long an AMS unit without a serial number waits for one: BamBuddy
# reports it a moment after it connects.
AMS_SERIAL_WAIT = 60.0
# How often one Home Assistant run reloads the entry for a printer's part that came after
# the setup: an AMS unit whose serial newly arrived (held, then a new device), or a chamber
# temperature or heater BamBuddy reports late.
RELOADS_PER_RUN = 3
# BamBuddy only publishes a command; the printer reports back about a
# second later.
REFRESH_AFTER_COMMAND = 1.5
# Once more a little later: some results the printer reports late, and
# BamBuddy's live connection never tells of some on their own (the print
# speed, the chamber target, the detection switches).
REFRESH_AFTER_COMMAND_AGAIN = 4.0
# BamBuddy's live connection tells of a printer's change: a read of it at
# most once in this many seconds by default; what comes meanwhile is read
# once after.
PUSH_GAP = 1
# The gaps Configure -> Settings -> Live updates offers.
PUSH_GAPS = (1, 2, 5)
# Waits between two attempts to open the live connection (seconds, each
# a fifth either way); back to the first after a connection that held this
# long.
LIVE_BACKOFF = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
LIVE_STEADY = 60.0
# Configure's test of the live connection: the token and the handshake
# together, behind a proxy that swallows the request too.
LIVE_TEST_TIMEOUT = 10.0
# Smart plugs: BamBuddy's list (from its database) once a minute; each
# plug's state every 15 s -- BamBuddy asks the plug itself each time --,
# and 2 s after a switch.
PLUG_INTERVAL = timedelta(seconds=15)
PLUG_LIST_INTERVAL = 60.0
# A smart plug entity ID no entity took for this long loses its statistics.
PLUG_STATISTICS_KEEP = timedelta(days=10)
# How often that is looked at, beside each setup.
PLUG_HISTORY_INTERVAL = timedelta(days=1)
REFRESH_AFTER_PLUG = 2.0
# A printer BamBuddy no longer lists: its list read so often until it is back.
MISSING_INTERVAL = timedelta(seconds=60)
# The printer's K profiles, once listed: what Set filament picks from for so
# long -- a printer may not answer the same question twice in a row.
K_PROFILES_KEEP = 600.0
# An empty list of K profiles that took this long is no answer: BamBuddy
# asks the printer three times, 5 s each, and then gives an empty list
# (about 16 s); an answer, also one without profiles, comes within about
# 11 s -- most at once.
K_PROFILES_NO_ANSWER = 14.0

# BamBuddy's print speed modes.
PRINT_SPEEDS = {1: "silent", 2: "standard", 3: "sport", 4: "ludicrous"}
