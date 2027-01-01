"""Global constants for the Minecraft monitoring bot."""
import os
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
DEV_GUILD_ID = os.getenv("DEV_GUILD_ID") or None

DB_PATH = os.getenv("DB_PATH", "mc_monitor.db")

# Roblox watch (/rbx). The presence endpoint can reject anonymous requests;
# if so, put the .ROBLOSECURITY cookie of a throwaway account in .env.
ROBLOX_COOKIE = os.getenv("ROBLOX_COOKIE") or None
# HTTP proxy used only by Roblox API requests (HTTPS uses CONNECT).
ROBLOX_PROXY = os.getenv("ROBLOX_PROXY", "").strip() or None
ROBLOX_WIREPROXY_CONFIG = os.getenv("ROBLOX_WIREPROXY_CONFIG", "").strip() or None
ROBLOX_ACCOUNT_ACTIVITY = os.getenv("ROBLOX_ACCOUNT_ACTIVITY", "0") == "1"
ROBLOX_ACCOUNT_ACTIVITY_INTERVAL = 120  # seconds (2m); independent of watched users
ROBLOX_POLL_INTERVAL = 5  # seconds

# How often (seconds) each tracked server's status EMBED is redrawn.
STATUS_UPDATE_INTERVAL = 30

# How often (seconds) each tracked server is polled for player join/leave
# changes. This runs independently of the embed refresh so join/leave
# messages post as close to the moment they happen as polling allows,
# rather than waiting for the next full embed refresh.
MEMBERS_POLL_INTERVAL = 5

DEFAULT_JAVA_PORT = 25565
DEFAULT_BEDROCK_PORT = 19132

DEFAULT_SERVER_LANGUAGE = "en"
DEFAULT_USER_LANGUAGE = "en"

EMBED_COLOR_ONLINE = 0x57F287
EMBED_COLOR_OFFLINE = 0xED4245
EMBED_COLOR_NEUTRAL = 0x5865F2

# Custom_id prefixes for persistent views
NOTIFY_BUTTON_PREFIX = "mc_notify_toggle"
