"""
Two independent background loops drive all live monitoring:

  - member_loop  (config.MEMBERS_POLL_INTERVAL, default 5s): pings every
    tracked server, posts join/leave notifications the moment a change is
    seen, and DMs "Notify When Online" subscribers the instant a server
    flips from offline to online. This is the loop that matters for
    "real-time" — it runs far more often than the embed redraw.
  - status_loop  (config.STATUS_UPDATE_INTERVAL, default 30s): pings every
    tracked server and redraws its status embed. Kept separate (and
    slower) so we don't hammer Discord's edit-message rate limits.

Both loops share `apply_ping()`, which is also called once immediately
after `/server`, `/server-edit`, and `/server-language` so the user isn't
stuck waiting for the next tick to see a result.

Note on "real-time": Minecraft's status protocol is poll-based, not a push
/webhook, so join/leave detection can only ever be as fast as the poll
interval (MEMBERS_POLL_INTERVAL). 5s is a good default — low enough to
feel immediate, high enough not to spam the server with pings.
"""
from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import tasks

from config import STATUS_UPDATE_INTERVAL, MEMBERS_POLL_INTERVAL
from database import ServerRecord
from localization import t
from utils.embeds import build_status_embed, NotifyToggleView
from utils.mcstatus_helper import ping_server, PingResult

log = logging.getLogger("mc-monitor")

# The two loops (and /server commands) can touch the same server at the same
# time. A per-server lock + a fresh DB read inside it stops them acting on a
# stale snapshot, which used to cause duplicate join/leave messages and
# duplicate "back online" DMs.
_locks: dict[int, asyncio.Lock] = {}

# A single dropped ping shouldn't flip a server to "offline" (that would
# wipe the player list and re-announce everyone as "joined" on the next
# successful ping). Require this many consecutive failed pings first.
OFFLINE_CONFIRMATIONS = 2
_fail_counts: dict[int, int] = {}

# Max servers pinged at once per loop tick.
MAX_CONCURRENT_PINGS = 10


async def _ping(server: ServerRecord) -> PingResult:
    bedrock_host = server.bedrock_host or server.host
    return await ping_server(server.host, bedrock_host, server.port)


async def apply_ping(bot, server: ServerRecord, ping: PingResult, *, update_embed: bool):
    lock = _locks.setdefault(server.id, asyncio.Lock())
    async with lock:
        fresh = await bot.db.get_server_by_id(server.id)
        if fresh is None:  # removed while we were pinging
            _locks.pop(server.id, None)
            _fail_counts.pop(server.id, None)
            return
        server = fresh
        was_online = bool(server.last_online)

        if ping.online:
            _fail_counts[server.id] = 0
        elif was_online:
            fails = _fail_counts.get(server.id, 0) + 1
            _fail_counts[server.id] = fails
            if fails < OFFLINE_CONFIRMATIONS:
                return  # probably a blip; wait for another failed ping

        if update_embed:
            await _update_status_embed(bot, server, ping)

        await _handle_membership_changes(bot, server, ping)

        if ping.online and not was_online:
            await _notify_subscribers(bot, server)

        # Java is the only protocol that exposes a player-name sample, so
        # that's what join/leave detection is based on. If the server is up
        # but Java didn't answer (e.g. Bedrock-only blip), keep the old list.
        if ping.java_supported:
            players = ping.java_player_names
        elif not ping.online:
            players = []
        else:
            players = server.last_players
        await bot.db.update_live_state(server.id, ping.online, players)


async def refresh_server(bot, server: ServerRecord) -> PingResult:
    """Full, immediate refresh: ping + embed + membership + notify. Used
    right after /server, /server-edit, /server-language so the user gets
    instant feedback instead of waiting for the next scheduled tick."""
    ping = await _ping(server)
    await apply_ping(bot, server, ping, update_embed=True)
    return ping


async def _update_status_embed(bot, server: ServerRecord, ping: PingResult):
    if not server.status_channel_id:
        return
    channel = bot.get_channel(server.status_channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(server.status_channel_id)
        except discord.HTTPException:
            return

    embed = build_status_embed(server, ping, server.language)
    view = None if ping.online else NotifyToggleView(server.id)

    message = None
    if server.status_message_id:
        try:
            message = await channel.fetch_message(server.status_message_id)
        except discord.HTTPException:
            message = None

    try:
        if message:
            await message.edit(embed=embed, view=view)
        else:
            message = await channel.send(embed=embed, view=view)
            await bot.db.set_status_message(server.id, channel.id, message.id)
    except discord.HTTPException as e:
        log.warning("Failed to update status embed for %s: %s", server.name, e)


async def _handle_membership_changes(bot, server: ServerRecord, ping: PingResult):
    if not server.members_channel_id or not ping.online or not ping.java_supported:
        return

    channel = bot.get_channel(server.members_channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(server.members_channel_id)
        except discord.HTTPException:
            return

    old_players = set(server.last_players)
    new_players = set(ping.java_player_names)

    joined = new_players - old_players
    left = old_players - new_players

    lang = server.language
    for player in sorted(joined):
        try:
            await channel.send(
                t(lang, "player_joined", player=player, name=server.name,
                  online=ping.java_players_online, max=ping.java_players_max)
            )
        except discord.HTTPException:
            pass
    for player in sorted(left):
        try:
            await channel.send(
                t(lang, "player_left", player=player, name=server.name,
                  online=ping.java_players_online, max=ping.java_players_max)
            )
        except discord.HTTPException:
            pass


async def _notify_subscribers(bot, server: ServerRecord):
    subscriber_ids = await bot.db.get_notify_subscribers(server.id)
    for user_id in subscriber_ids:
        try:
            user = bot.get_user(user_id) or await bot.fetch_user(user_id)
            lang = await bot.db.get_user_language(user_id)
            await user.send(t(lang, "notify_dm", name=server.name))
        except discord.HTTPException:
            pass
    await bot.db.clear_notify_subscribers(server.id)


async def _poll_all(bot, *, update_embed: bool):
    servers = await bot.db.all_servers()
    sem = asyncio.Semaphore(MAX_CONCURRENT_PINGS)

    async def one(server: ServerRecord):
        async with sem:
            try:
                ping = await _ping(server)
                await apply_ping(bot, server, ping, update_embed=update_embed)
            except Exception:
                log.exception("Error polling %s (%s)", server.name, server.id)

    await asyncio.gather(*(one(s) for s in servers))


def start_monitor_loops(bot):
    @tasks.loop(seconds=MEMBERS_POLL_INTERVAL)
    async def member_loop():
        await _poll_all(bot, update_embed=False)

    @member_loop.before_loop
    async def before_members():
        await bot.wait_until_ready()

    @tasks.loop(seconds=STATUS_UPDATE_INTERVAL)
    async def status_loop():
        await _poll_all(bot, update_embed=True)

    @status_loop.before_loop
    async def before_status():
        await bot.wait_until_ready()

    member_loop.start()
    status_loop.start()
    return member_loop, status_loop
