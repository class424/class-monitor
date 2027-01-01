# Deploy on FadeHost (free, no renewal)

1. Create account: https://laplace.fadehost.com/register?intent=bot&kind=discord (no credit card)
2. Host a bot -> connect GitHub repo OR upload this folder's contents (zip: monitor-bot-fadehost.zip)
3. Set environment variables in the panel (never commit .env):
   - DISCORD_TOKEN = <your Discord bot token>            (required)
   - ROBLOX_COOKIE = <claass424 .ROBLOSECURITY value>    (optional, for /rbx-server friend data)
   - DEV_GUILD_ID = (leave empty for global sync)
   - ROBLOX_PROXY = (leave EMPTY on FadeHost - no wireproxy there)
   - ROBLOX_WIREPROXY_CONFIG = (leave EMPTY)
   - ROBLOX_ACCOUNT_ACTIVITY = 0 (requires proxy; disabled on this host)
4. Deploy. Python is detected from requirements.txt; start command is `python bot.py`.

Notes:
- mc_monitor.db is included so existing /rbx watches persist. Back it up regularly (FadeHost free disk: 3 GB).
- Without wireproxy, Roblox requests go direct from the host IP. If Roblox rejects the
  cookie from a datacenter IP, the bot still runs (Minecraft monitoring + Discord alerts);
  only cookie-dependent Roblox features (/rbx-server friends-first lookup) may degrade.
- Watched Roblox presence polling: every 5s. Country/account check: disabled here (needs proxy).
