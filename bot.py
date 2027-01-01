"""
Minecraft Server Monitoring Discord Bot.

Setup:
    1. pip install -r requirements.txt
    2. Copy .env.example to .env and fill in DISCORD_TOKEN
    3. python bot.py

See README.md for the full command list.
"""
from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import commands

import config
from database import Database
from utils.embeds import NotifyToggleView
from utils.monitor import start_monitor_loops

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("mc-monitor")

INTENTS = discord.Intents.default()
# No privileged intents are required: we only need to send messages / edit
# embeds and read slash command interactions.


class MCMonitorBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=commands.when_mentioned, intents=INTENTS)
        self.db = Database(config.DB_PATH)

    async def setup_hook(self):
        await self.db.connect()

        for ext in ("cogs.server_cog", "cogs.members_cog", "cogs.settings_cog", "cogs.roblox"):
            await self.load_extension(ext)

        # Re-register persistent "Notify When Online" buttons for every
        # server that's currently offline, so the buttons keep working
        # across restarts.
        offline_servers = [s for s in await self.db.all_servers() if not s.last_online]
        for s in offline_servers:
            self.add_view(NotifyToggleView(s.id))

        if config.DEV_GUILD_ID:
            guild = discord.Object(id=int(config.DEV_GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Synced commands to dev guild %s", config.DEV_GUILD_ID)
        else:
            await self.tree.sync()
            log.info("Synced global commands")

        self.member_loop, self.status_loop = start_monitor_loops(self)

    async def on_ready(self):
        log.info("Logged in as %s (%s)", self.user, self.user.id)

    async def close(self):
        for loop in (getattr(self, "member_loop", None), getattr(self, "status_loop", None)):
            if loop is not None:
                loop.cancel()
        await self.db.close()
        await super().close()


async def main():
    if not config.DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN is not set. Copy .env.example to .env and fill it in.")

    proxy_process = None
    try:
        if config.ROBLOX_WIREPROXY_CONFIG:
            if not config.ROBLOX_PROXY:
                raise SystemExit("ROBLOX_PROXY must be set when starting wireproxy.")
            proxy_process = await asyncio.create_subprocess_exec(
                "wireproxy", "-s", "-c", config.ROBLOX_WIREPROXY_CONFIG,
            )
            await asyncio.sleep(0.5)
            if proxy_process.returncode is not None:
                raise SystemExit("Roblox VPN proxy failed to start; check its configuration and port.")
            log.info("Started local VPN proxy for Roblox requests")
        bot = MCMonitorBot()
        async with bot:
            await bot.start(config.DISCORD_TOKEN)
    finally:
        if proxy_process is not None and proxy_process.returncode is None:
            try:
                proxy_process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proxy_process.wait(), timeout=5)
            except asyncio.TimeoutError:
                proxy_process.kill()
                await proxy_process.wait()


if __name__ == "__main__":
    asyncio.run(main())
