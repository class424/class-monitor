"""
Roblox watch:  /rbx, /rbx-remove, /rbx-list

    /rbx user:<username> [ping:<@role or @member>] [channel:<#channel>]
        Watch a Roblox user. When they go from offline to online the bot
        posts in `channel` (default: the channel you ran the command in) and
        pings `ping` if given. Running it again for the same user changes
        the channel / ping.

Roblox's presence endpoint can reject anonymous requests (401/403). If
/rbx says it couldn't reach Roblox, set ROBLOX_COOKIE in .env to the
.ROBLOSECURITY cookie of a throwaway account (never your main one).
"""
from __future__ import annotations

import logging
import asyncio
import json
from datetime import datetime, timezone
from typing import Optional, Union

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
from localization import t
from utils.permissions import can_manage_servers
from utils.roblox_server import RobloxServerInfo, RobloxServerReportView
from utils.roblox_avatars import fetch_server_avatar_grid

log = logging.getLogger("mc-monitor")

USERS_URL = "https://users.roblox.com/v1/usernames/users"
PRESENCE_URL = "https://presence.roblox.com/v1/presence/users"

# userPresenceType: 0 offline, 1 online (site/app), 2 in a game, 3 in Studio


class RobloxCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: Optional[aiohttp.ClientSession] = None
        self.server_info = RobloxServerInfo()

    async def cog_load(self):
        headers = {"User-Agent": "mc-monitor-bot"}
        if config.ROBLOX_COOKIE:
            headers["Cookie"] = f".ROBLOSECURITY={config.ROBLOX_COOKIE}"
        self.session = aiohttp.ClientSession(
            headers=headers, timeout=aiohttp.ClientTimeout(total=15)
        )
        self.poll.change_interval(seconds=config.ROBLOX_POLL_INTERVAL)
        self.poll.start()
        if config.ROBLOX_ACCOUNT_ACTIVITY:
            if config.ROBLOX_COOKIE and config.ROBLOX_PROXY:
                self.account_activity.change_interval(seconds=config.ROBLOX_ACCOUNT_ACTIVITY_INTERVAL)
                self.account_activity.start()
            else:
                log.warning("Roblox account activity requires both a cookie and a proxy; disabled")

    async def cog_unload(self):
        self.poll.cancel()
        self.account_activity.cancel()
        if self.session:
            await self.session.close()

    async def _check_account_location(self):
        """Authenticated account requests through the configured VPN only.

        These requests do not force a country update or simulate gameplay.
        """
        if not config.ROBLOX_COOKIE or not config.ROBLOX_PROXY:
            raise RuntimeError("Account activity requires an authenticated VPN connection")
        async with self.session.get(
            "https://users.roblox.com/v1/users/authenticated",
            proxy=config.ROBLOX_PROXY,
        ) as response:
            response.raise_for_status()
            await response.json()
        async with self.session.get(
            "https://accountsettings.roblox.com/v1/account/settings/account-country",
            proxy=config.ROBLOX_PROXY,
        ) as response:
            response.raise_for_status()
            country = ((await response.json()).get("value") or {}).get("countryName", "Unknown")
        log.info("Roblox account requests through VPN succeeded; saved account country: %s", country)
        return country

    @tasks.loop(seconds=120)
    async def account_activity(self):
        try:
            await self._check_account_location()
        except aiohttp.ClientResponseError as error:
            log.warning("Roblox account VPN check failed (HTTP %s)", error.status)
            if error.status == 401:
                log.warning("Roblox cookie needs replacement; stopping account activity")
                self.account_activity.stop()
        except (aiohttp.ClientError, TimeoutError):
            log.warning("Roblox account VPN check could not connect; no direct fallback used")

    @account_activity.before_loop
    async def _before_account_activity(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------- Roblox API
    async def _resolve_user(self, username: str) -> Optional[tuple[int, str]]:
        """Username -> (id, canonical name), or None if there's no such user."""
        async with self.session.post(
            USERS_URL, json={"usernames": [username], "excludeBannedUsers": False},
            proxy=config.ROBLOX_PROXY,
        ) as resp:
            resp.raise_for_status()
            data = (await resp.json()).get("data", [])
        if not data:
            return None
        return data[0]["id"], data[0]["name"]

    async def _presences(self, ids: list[int]) -> dict[int, dict]:
        out: dict[int, dict] = {}
        for i in range(0, len(ids), 100):
            async with self.session.post(
                PRESENCE_URL, json={"userIds": ids[i:i + 100]},
                proxy=config.ROBLOX_PROXY,
            ) as resp:
                resp.raise_for_status()
                for p in (await resp.json()).get("userPresences", []):
                    out[p["userId"]] = p
        self.server_info.observe(out)
        return out

    # --------------------------------------------------------------- commands
    async def _get_roblox_json(self, url, *, params=None):
        async with self.session.get(url, params=params, proxy=config.ROBLOX_PROXY) as response:
            response.raise_for_status()
            return await response.json()

    async def _account_online_friend_ids(self):
        """Read friends of the cookie account, not the requested Roblox user."""
        if not config.ROBLOX_COOKIE:
            return []
        account = await self._get_roblox_json("https://users.roblox.com/v1/users/authenticated")
        account_id = account["id"]
        data = await self._get_roblox_json(
            f"https://friends.roblox.com/v1/users/{account_id}/friends/online",
            params={"userSort": 0},
        )
        return sorted({row["id"] for row in data.get("data", [])
                       if isinstance(row.get("id"), int) and not isinstance(row["id"], bool)
                       and row["id"] > 0})

    async def _report_avatars(self, server, players):
        if server and server.get("playerTokens"):
            try:
                async with asyncio.timeout(12):
                    grid, shown, total = await fetch_server_avatar_grid(self.session, server, config.ROBLOX_PROXY)
                if grid:
                    return grid, shown, total, "Server avatar previews"
            except (aiohttp.ClientError, TimeoutError, OSError):
                pass
        return None, 0, 0, "Server avatars"

    @app_commands.command(name="rbx-server", description="Show available server details for a Roblox user.")
    @app_commands.describe(user="Roblox username or numeric user ID (not display name)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 30, key=lambda interaction: (interaction.guild_id, interaction.user.id))
    async def rbx_server(self, interaction: discord.Interaction, user: str):
        await interaction.response.defer(thinking=True)
        try:
            async with asyncio.timeout(80):
                query = user.strip().lstrip("@")
                if query.isdigit() and int(query) > 0:
                    user_id = int(query)
                else:
                    resolved = await self._resolve_user(query)
                    if resolved is None:
                        await interaction.followup.send("Roblox username not found. Use the username, not the display name.", allowed_mentions=discord.AllowedMentions.none())
                        return
                    user_id = resolved[0]
                profile = await self._get_roblox_json(f"https://users.roblox.com/v1/users/{user_id}")
                presences = await self._presences([user_id])
                presence = presences.get(user_id, {})
                key = self.server_info.server_key(presence)
                server, server_type, note = None, "Unverified", None
                players = {}
                if key:
                    server, server_type, note = await self.server_info.find_server(
                        self._get_roblox_json, *key, friends_first=bool(config.ROBLOX_COOKIE),
                    )
                    players[user_id] = profile
                    # Include the cookie account's online friends even if nobody
                    # added them to /rbx. Presence must confirm the exact instance.
                    watches = await self.bot.db.list_roblox_watches(interaction.guild_id)
                    friend_ids = []
                    try:
                        friend_ids = await self._account_online_friend_ids()
                    except (aiohttp.ClientError, TimeoutError):
                        note = (note + " " if note else "") + "The connected account's online friends could not be loaded."
                    watched_ids = [w["roblox_id"] for w in watches][:100]
                    candidates = [uid for uid in dict.fromkeys(friend_ids + watched_ids) if uid != user_id]
                    try:
                        other_presences = await self._presences(candidates) if candidates else {}
                        same_server = {uid for uid, item in other_presences.items() if self.server_info.server_key(item) == key}
                        known_ids = self.server_info.exposed_player_ids(server) | same_server
                        known_ids.discard(user_id)
                        ordered_ids = sorted(known_ids)
                        for offset in range(0, len(ordered_ids), 100):
                            async with self.session.post(
                                "https://users.roblox.com/v1/users",
                                json={"userIds": ordered_ids[offset:offset + 100], "excludeBannedUsers": False},
                                proxy=config.ROBLOX_PROXY,
                            ) as response:
                                response.raise_for_status()
                                for player in (await response.json()).get("data", []):
                                    if player.get("id") in known_ids:
                                        players[player["id"]] = player
                    except (aiohttp.ClientError, TimeoutError):
                        note = (note + " " if note else "") + "Additional player identities could not be refreshed."
                if key:
                    latest = (await self._presences([user_id])).get(user_id, {})
                    if self.server_info.server_key(latest) != key:
                        presence = latest
                        server, server_type = None, "Unverified"
                        players = {user_id: profile} if self.server_info.server_key(latest) else {}
                        note = "The user changed servers or status during this lookup. Run the command again for fresh server details."
                pages = self.server_info.build_pages(profile, presence, server, server_type, players, note)
                link = self._server_join_url(presence)
                reply = {"embed": pages[0], "allowed_mentions": discord.AllowedMentions.none()}
                if self.server_info.server_key(presence):
                    avatar_image, shown, preview_count, avatar_label = await self._report_avatars(server, players)
                    if avatar_image:
                        reply["file"] = discord.File(avatar_image, filename="server-avatars.png")
                        caption = f"{shown} previews • 5 per row"
                        population = (server or {}).get("playing")
                        if population is not None:
                            caption += f" • {population} players in server"
                        for page in pages:
                            page.set_image(url="attachment://server-avatars.png")
                            page.add_field(name=avatar_label, value=caption, inline=False)
                    else:
                        for page in pages:
                            reason = ("The exact server was not found in the public server list; its player previews could not be retrieved."
                                      if server is None else "Roblox did not return usable player previews for this server.")
                            page.add_field(name="Server avatars", value=reason, inline=False)
                    log.info("Roblox server report avatars: source=%s displayed=%d returned=%d public_server_match=%s",
                             avatar_label, shown, preview_count, server is not None)
                else:
                    for page in pages:
                        page.add_field(name="Server avatars", value="A visible server ID is needed to confirm which players' avatars belong here.", inline=False)
                if link or len(pages) > 1:
                    reply["view"] = RobloxServerReportView(pages, link)
                await interaction.followup.send(**reply)
        except aiohttp.ClientResponseError as error:
            message = "Roblox could not complete this lookup (HTTP %s). Try again shortly." % error.status
            if error.status == 404:
                message = "Roblox user not found. Check the username or user ID."
            await interaction.followup.send(message, allowed_mentions=discord.AllowedMentions.none())
        except (aiohttp.ClientError, TimeoutError):
            await interaction.followup.send("The Roblox lookup timed out or the VPN could not connect. Please try again.", allowed_mentions=discord.AllowedMentions.none())

    @rbx_server.error
    async def rbx_server_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(f"Please wait {error.retry_after:.0f} seconds before another server lookup.", ephemeral=True)
        else:
            raise error

    @app_commands.command(name="rbx", description="Get a message when a Roblox user comes online.")
    @app_commands.describe(
        user="Roblox username to watch",
        ping="Role or member to ping when they come online (optional)",
        channel="Channel to post in (defaults to this channel)",
    )
    @app_commands.guild_only()
    async def rbx(
        self,
        interaction: discord.Interaction,
        user: str,
        ping: Optional[Union[discord.Member, discord.Role]] = None,
        channel: Optional[discord.TextChannel] = None,
    ):
        if not isinstance(interaction.user, discord.Member):
            return
        lang = await self.bot.db.get_user_language(interaction.user.id)
        if not await can_manage_servers(self.bot, interaction.user):
            await interaction.response.send_message(t(lang, "no_permission"), ephemeral=True)
            return

        target = channel or interaction.channel
        if not target.permissions_for(interaction.guild.me).send_messages:
            await interaction.response.send_message(
                t(lang, "rbx_bad_channel", channel=target.mention), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        username = user.strip()
        try:
            resolved = await self._resolve_user(username)
            if resolved is None:
                await interaction.followup.send(t(lang, "rbx_user_not_found", user=username))
                return
            rbx_id, rbx_name = resolved
            presence = (await self._presences([rbx_id])).get(rbx_id, {})
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("Roblox lookup failed for %r: %s", username, e)
            await interaction.followup.send(t(lang, "rbx_api_error", user=username))
            return

        created = await self.bot.db.add_roblox_watch(
            guild_id=interaction.guild_id,
            roblox_id=rbx_id,
            roblox_name=rbx_name,
            channel_id=target.id,
            ping_id=ping.id if ping else interaction.user.id,
            ping_is_role=isinstance(ping, discord.Role),
            created_by=interaction.user.id,
            last_online=presence.get("userPresenceType", 0) != 0,
        )
        row = next((w for w in await self.bot.db.list_roblox_watches(interaction.guild_id)
                    if w["roblox_id"] == rbx_id), None)
        if (presence.get("userPresenceType", 0) != 0 and row
                and (created or not row["last_online"] or not row["session_started_at"])):
            now = datetime.now(timezone.utc).isoformat()
            key = self._game_key(presence)
            game = self._game_name(presence)
            history = [{"name": game, "joined_at": now}] if key and game else []
            await self.bot.db.update_roblox_presence(
                row["id"], online=True,
                session_started_at=now, game_key=key,
                game_started_at=now if key else None, games_seen=history,
            )
            message_id = await self._announce(row, presence, now, now if key else None, history)
            await self.bot.db.set_roblox_status_message(row["id"], message_id)
            if message_id:
                await self._send_ping(row, f"🟢 **{rbx_name} is online.**")
        ping_txt = f" and ping {ping.mention}" if ping else " and ping you"
        key = "rbx_added" if created else "rbx_updated"
        await interaction.followup.send(
            t(lang, key, user=rbx_name, channel=target.mention, ping=ping_txt)
        )

    @app_commands.command(name="rbx-remove", description="Stop watching a Roblox user.")
    @app_commands.describe(user="Roblox username to stop watching")
    @app_commands.guild_only()
    async def rbx_remove(self, interaction: discord.Interaction, user: str):
        if not isinstance(interaction.user, discord.Member):
            return
        lang = await self.bot.db.get_user_language(interaction.user.id)
        if not await can_manage_servers(self.bot, interaction.user):
            await interaction.response.send_message(t(lang, "no_permission"), ephemeral=True)
            return

        watches = await self.bot.db.list_roblox_watches(interaction.guild_id)
        match = next((w for w in watches if w["roblox_name"].lower() == user.strip().lower()), None)
        if match is None:
            await interaction.response.send_message(
                t(lang, "rbx_not_found", user=user), ephemeral=True
            )
            return
        await self.bot.db.remove_roblox_watch(interaction.guild_id, match["roblox_id"])
        await interaction.response.send_message(
            t(lang, "rbx_removed", user=match["roblox_name"]), ephemeral=True
        )

    @rbx_remove.autocomplete("user")
    async def rbx_remove_autocomplete(self, interaction: discord.Interaction, current: str):
        watches = await self.bot.db.list_roblox_watches(interaction.guild_id)
        return [
            app_commands.Choice(name=w["roblox_name"], value=w["roblox_name"])
            for w in watches if current.lower() in w["roblox_name"].lower()
        ][:25]

    @app_commands.command(name="rbx-list", description="List the Roblox users being watched here.")
    @app_commands.guild_only()
    async def rbx_list(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        lang = await self.bot.db.get_user_language(interaction.user.id)
        rows = await self.bot.db.list_roblox_watches(interaction.guild_id)
        if not rows:
            await interaction.followup.send(t(lang, "rbx_list_empty"), ephemeral=True)
            return
        lines = []
        for r in rows:
            who = ""
            if r["ping_id"]:
                who = f" → <@&{r['ping_id']}>" if r["ping_is_role"] else f" → <@{r['ping_id']}>"
            dot = "🟢" if r["last_online"] else "🔴"
            lines.append(f"{dot} **{r['roblox_name']}** in <#{r['channel_id']}>{who}")
        embed = discord.Embed(
            title=t(lang, "rbx_list_title"), description="\n".join(lines),
            color=discord.Color.blurple(),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ---------------------------------------------------------------- polling
    @tasks.loop(seconds=5)
    async def poll(self):
        watches = await self.bot.db.all_roblox_watches()
        if not watches:
            return
        try:
            presences = await self._presences(list({w["roblox_id"] for w in watches}))
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning("Roblox presence request failed: %s", e)
            return

        for w in watches:
            try:
                p = presences.get(w["roblox_id"])
                if p is None:
                    continue
                online = p.get("userPresenceType", 0) != 0
                now = datetime.now(timezone.utc).isoformat()
                was_online = bool(w["last_online"])
                if not online and not was_online:
                    continue

                tracking_started = online and not w["session_started_at"]
                session_start = w["session_started_at"] if was_online else None
                history = json.loads(w["games_seen"] or "[]") if was_online else []
                if online and not session_start:
                    session_start = now
                key = self._game_key(p) if online else None
                previous_key = w["current_game_key"] if was_online else None
                game_start = w["game_started_at"] if key and key == previous_key else None
                game = self._game_name(p) if key else None
                game_joined = bool(online and key and key != previous_key)
                presence_changed = key != previous_key
                if previous_key and previous_key != key:
                    self._close_active_game(history, now)
                if game_joined:
                    game_start = now
                    history.append({"name": game or "Unknown game", "joined_at": now})
                    history = history[-100:]

                await self.bot.db.update_roblox_presence(
                    w["id"], online=online, session_started_at=session_start,
                    game_key=key, game_started_at=game_start, games_seen=history,
                )
                if online:
                    message_id = await self._announce(
                        w, p, session_start, game_start, history
                    )
                    await self.bot.db.set_roblox_status_message(w["id"], message_id)
                    ping_event = not was_online or tracking_started or presence_changed
                    if message_id and ping_event:
                        if not was_online or tracking_started:
                            text = f"🟢 **{w['roblox_name']} is online.**"
                        elif game_joined:
                            text = f"🎮 **{w['roblox_name']} joined {game or 'a game'}.**"
                        else:
                            text = f"↩️ **{w['roblox_name']} left the game.**"
                        await self._send_ping(w, text)
                else:
                    await self._announce(
                        w, p, session_start, None, history, offline=True
                    )
                    await self.bot.db.set_roblox_status_message(w["id"], None)
                    await self._send_ping(w, f"🔴 **{w['roblox_name']} went offline.**")
                    await self._send_offline_notice(w)
            except Exception:
                log.exception("Error handling Roblox watch %s", w["id"])

    @poll.before_loop
    async def _before_poll(self):
        await self.bot.wait_until_ready()

    @staticmethod
    def _game_key(presence: dict) -> Optional[str]:
        if presence.get("userPresenceType") != 2:
            return None
        for field in ("universeId", "rootPlaceId", "placeId"):
            if presence.get(field):
                return f"{field}:{presence[field]}"
        return presence.get("lastLocation") or None

    @staticmethod
    def _game_name(presence: dict) -> Optional[str]:
        return presence.get("lastLocation") or None

    @staticmethod
    def _server_join_url(presence: dict) -> Optional[str]:
        """Mobile app handoff targeting the exact disclosed server."""
        return RobloxServerInfo.join_url(presence)

    async def _announce(self, w, presence: dict, session_start: Optional[str],
                        game_start: Optional[str], history: list[dict], *,
                        offline: bool = False) -> Optional[int]:
        channel = self.bot.get_channel(w["channel_id"])
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(w["channel_id"])
            except discord.HTTPException:
                return None

        in_game = not offline and presence.get("userPresenceType") == 2
        game = self._game_name(presence) if in_game else None
        title = (f"🔴 {w['roblox_name']} went offline" if offline else
                 f"🎮 {w['roblox_name']} is playing" if in_game else
                 f"🟢 {w['roblox_name']} is online")
        embed = discord.Embed(
            title=title,
            color=discord.Color.red() if offline else discord.Color.green(),
        )
        playing = discord.utils.escape_markdown(game) if game else ("In a game" if in_game else "Not in a game")
        launch_url = self._server_join_url(presence) if in_game else None
        if launch_url:
            playing = f"[{playing}]({launch_url})"
        embed.add_field(name="🎮 Playing", value=playing, inline=False)
        embed.add_field(name="🕒 Online since", value=self._time_label(session_start), inline=True)
        if session_start:
            embed.add_field(
                name="⏱️ Online duration",
                value=self._duration_label(self._elapsed_seconds(session_start)),
                inline=True,
            )
        if in_game and game_start:
            embed.add_field(
                name="🚀 Playing this game for",
                value=self._duration_label(self._elapsed_seconds(game_start)),
                inline=True,
            )
        embed.add_field(
            name="🕹️ Games played while online",
            value=self._games_summary(history, in_game), inline=False,
        )
        view = None
        if in_game:
            server_join_url = self._server_join_url(presence)
            if server_join_url:
                view = discord.ui.View(timeout=None)
                view.add_item(discord.ui.Button(
                    label="Join server",
                    emoji="🎮",
                    style=discord.ButtonStyle.link,
                    url=server_join_url,
                ))
            else:
                embed.add_field(
                    name="Server link unavailable",
                    value="Roblox has not shared the exact server's join details.",
                    inline=False,
                )
        try:
            if w["status_message_id"]:
                message = channel.get_partial_message(w["status_message_id"])
                try:
                    await message.edit(content=None, embed=embed, view=view,
                                       allowed_mentions=discord.AllowedMentions.none())
                    return message.id
                except discord.NotFound:
                    pass
            message = await channel.send(embed=embed, view=view,
                                         allowed_mentions=discord.AllowedMentions.none())
            return message.id
        except discord.HTTPException as e:
            log.warning("Couldn't post Roblox alert: %s", e)
            return w["status_message_id"]

    async def _send_offline_notice(self, w):
        channel = self.bot.get_channel(w["channel_id"])
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(w["channel_id"])
            except discord.HTTPException:
                return
        try:
            await channel.send(
                f"🔴 **{w['roblox_name']} went offline.**",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as e:
            log.warning("Couldn't post Roblox offline notice: %s", e)

    async def _send_ping(self, w, text: str):
        channel = self.bot.get_channel(w["channel_id"])
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(w["channel_id"])
            except discord.HTTPException:
                return

        mention = ""
        allowed = discord.AllowedMentions.none()
        if w["ping_id"]:
            if w["ping_is_role"]:
                mention = f"<@&{w['ping_id']}> "
                allowed = discord.AllowedMentions(roles=[discord.Object(w["ping_id"])])
            else:
                mention = f"<@{w['ping_id']}> "
                allowed = discord.AllowedMentions(users=[discord.Object(w["ping_id"])])
        try:
            message = await channel.send(mention + text, allowed_mentions=allowed)
            await message.delete()
        except discord.HTTPException as e:
            log.warning("Couldn't send Roblox ping: %s", e)

    @staticmethod
    def _elapsed_seconds(start: str, end: Optional[str] = None) -> int:
        try:
            start_time = datetime.fromisoformat(start)
            end_time = datetime.fromisoformat(end) if end else datetime.now(timezone.utc)
            return max(0, int((end_time - start_time).total_seconds()))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _duration_label(seconds: int) -> str:
        hours, remainder = divmod(max(0, seconds), 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {seconds}s"
        return f"{seconds}s"

    @classmethod
    def _close_active_game(cls, history: list[dict], end: str):
        for entry in reversed(history):
            if not entry.get("left_at"):
                entry["left_at"] = end
                entry["duration_seconds"] = cls._elapsed_seconds(entry.get("joined_at"), end)
                return

    def _games_summary(self, history: list[dict], in_game: bool) -> str:
        totals: dict[str, int] = {}
        unknown: set[str] = set()
        active: set[str] = set()
        now = datetime.now(timezone.utc).isoformat()
        for index, entry in enumerate(history):
            name = entry.get("name") or "Unknown game"
            if "duration_seconds" in entry:
                duration = entry["duration_seconds"] or 0
            elif entry.get("left_at"):
                duration = self._elapsed_seconds(entry.get("joined_at"), entry["left_at"])
            elif in_game and index == len(history) - 1:
                duration = self._elapsed_seconds(entry.get("joined_at"), now)
                active.add(name)
            else:
                unknown.add(name)
                continue
            totals[name] = totals.get(name, 0) + duration

        lines = []
        for name, duration in totals.items():
            state = " · playing" if name in active else ""
            lines.append(f"• {name} — {self._duration_label(duration)}{state}")
        lines.extend(f"• {name} — duration unavailable" for name in unknown if name not in totals)
        if not lines:
            return "None yet"
        summary = "\n".join(lines[-15:])
        return summary if len(summary) <= 1000 else summary[:997] + "..."

    @staticmethod
    def _time_label(value: str) -> str:
        try:
            return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        except (TypeError, ValueError):
            return "Just now"

async def setup(bot: commands.Bot):
    await bot.add_cog(RobloxCog(bot))
