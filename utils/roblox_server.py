"""Server reports using disclosed Roblox data; never infer hidden player identities."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import UUID
from urllib.parse import urlencode

import aiohttp
import discord


class RobloxServerInfo:
    def __init__(self):
        self.observations = {}

    @staticmethod
    def server_key(presence):
        if presence.get('userPresenceType') != 2:
            return None
        place = presence.get('placeId')
        if isinstance(place, bool) or not str(place).isdigit() or int(place) <= 0:
            return None
        try:
            return int(place), str(UUID(str(presence.get('gameId'))))
        except (ValueError, TypeError, AttributeError):
            return None

    @staticmethod
    def join_url(presence):
        key = RobloxServerInfo.server_key(presence)
        if key is None:
            return None
        place_id, instance_id = key
        query = urlencode({'placeId': place_id, 'gameInstanceId': instance_id})
        # Discord accepts web URLs for link buttons. Roblox's mobile handoff
        # carries a native app URI, with the web launcher only as a fallback.
        return 'https://ro.blox.com/Ebh5?' + urlencode({
            'af_dp': 'roblox://' + query,
            'af_web_dp': 'https://www.roblox.com/games/start?' + query,
        })

    def observe(self, presences, now=None):
        now = now or datetime.now(timezone.utc)
        # Keep only recently confirmed observations. A new process starts fresh.
        self.observations = {uid: value for uid, value in self.observations.items()
                             if (now - value['last']).total_seconds() <= 45}
        for uid, presence in presences.items():
            key = self.server_key(presence)
            previous = self.observations.get(uid)
            if key is None:
                self.observations.pop(uid, None)
                continue
            since = previous['since'] if previous and previous['key'] == key else now
            self.observations[uid] = {'key': key, 'since': since, 'last': now}
        # Bound memory even if many users issue one-off lookups.
        if len(self.observations) > 2000:
            newest = sorted(self.observations, key=lambda uid: self.observations[uid]['last'], reverse=True)[:2000]
            self.observations = {uid: self.observations[uid] for uid in newest}

    async def find_server(self, get_json, place_id, instance_id, *, max_pages=10, friends_first=False):
        """Check the connected account's friend servers before the public list."""
        if friends_first:
            cursor, seen = None, set()
            try:
                async with asyncio.timeout(8):
                    for _ in range(5):
                        params = {'limit': 100, 'excludeFullGames': 'false'}
                        if cursor:
                            params['cursor'] = cursor
                        data = await get_json(
                            f'https://games.roblox.com/v1/games/{place_id}/servers/Friend', params=params,
                        )
                        for server in data.get('data', []):
                            if str(server.get('id', '')).lower() == instance_id.lower():
                                return server, 'Unverified', 'Found in the connected account’s friend-server list; public/private type is not confirmed.'
                        cursor = data.get('nextPageCursor')
                        if not cursor or cursor in seen:
                            break
                        seen.add(cursor)
            except (aiohttp.ClientError, TimeoutError):
                pass
        # Only a positive public-list match proves the server is public.
        cursors = {'Asc': None, 'Desc': None}
        seen_cursors = {'Asc': set(), 'Desc': set()}
        exhausted = set()
        try:
            async with asyncio.timeout(25):
                for page in range(max_pages):
                    order = 'Asc' if page % 2 == 0 else 'Desc'
                    if order in exhausted:
                        order = 'Desc' if order == 'Asc' else 'Asc'
                    if order in exhausted:
                        break
                    params = {'limit': 100, 'excludeFullGames': 'false', 'sortOrder': order}
                    if cursors[order]:
                        params['cursor'] = cursors[order]
                    data = await get_json(
                        f'https://games.roblox.com/v1/games/{place_id}/servers/Public', params=params,
                    )
                    for server in data.get('data', []):
                        if str(server.get('id', '')).lower() == instance_id.lower():
                            return server, 'Public', None
                    cursor = data.get('nextPageCursor')
                    if not cursor:
                        return None, 'Unverified', 'Not found in the current public server list. This does not prove it is private.'
                    if cursor in seen_cursors[order]:
                        exhausted.add(order)
                    else:
                        seen_cursors[order].add(cursor)
                        cursors[order] = cursor
                return None, 'Unverified', 'Public-server search limit reached; server type and population could not be verified.'
        except (aiohttp.ClientError, TimeoutError):
            return None, 'Unverified', 'Roblox server details are temporarily unavailable; server type could not be verified.'

    @staticmethod
    def exposed_player_ids(server):
        ids = set()
        for player in (server or {}).get('players', []):
            value = player.get('id') if isinstance(player, dict) else player
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                ids.add(value)
        return ids

    @staticmethod
    def _safe(text, limit=150):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(str(text)))[:limit]

    def build_embed(self, target, presence, server, server_type, players, note=None):
        now = datetime.now(timezone.utc)
        key = self.server_key(presence)
        embed = discord.Embed(title='Roblox • Server information', color=discord.Color.blurple(), timestamp=now)
        username = self._safe(target['name'])
        display = self._safe(target.get('displayName') or target['name'])
        embed.description = f'**{display}** (@{username})'
        state = {0: 'Offline or status hidden', 1: 'Online, not in a game', 2: 'In a game', 3: 'In Roblox Studio'}.get(presence.get('userPresenceType'), 'Status unavailable')
        embed.add_field(name='Activity', value=state, inline=True)
        launch_url = self.join_url(presence)
        experience = self._safe(presence.get('lastLocation') or 'Not shared', 250)
        if launch_url:
            experience = f'[{experience}]({launch_url})'
        embed.add_field(name='Experience', value=experience, inline=True)
        if not key:
            embed.add_field(name='Server details unavailable', value='Roblox has not shared a current place and server ID. An online account alone is not enough to find its server.', inline=False)
            embed.add_field(name='Player roster & time in server', value='Unavailable without visible server details. Roblox does not provide player join timestamps through presence.', inline=False)
            embed.set_footer(text='Visibility depends on Roblox privacy settings. Checked just now.')
            return embed
        place_id, instance_id = key
        embed.add_field(name='Server type', value=server_type, inline=True)
        playing = (server or {}).get('playing')
        maximum = (server or {}).get('maxPlayers')
        population = f'{playing} / {maximum}' if playing is not None and maximum is not None else 'Not available'
        embed.add_field(name='Players / capacity', value=population, inline=True)
        ping = (server or {}).get('ping')
        fps = (server or {}).get('fps')
        performance = []
        if isinstance(ping, (int, float)):
            performance.append(f'Ping: {ping:g} ms')
        if isinstance(fps, (int, float)):
            performance.append(f'FPS: {fps:.1f}')
        if performance:
            embed.add_field(name='Server performance', value=' • '.join(performance), inline=False)
        embed.add_field(name='Place', value=f'[{place_id}]({launch_url})', inline=True)
        embed.add_field(name='Server instance', value=f'`{instance_id}`', inline=False)
        roster = []
        for uid, profile in sorted(players.items(), key=lambda pair: pair[1].get('name', '').lower()):
            name = self._safe(profile['name'], 40)
            display_name = self._safe(profile.get('displayName') or profile['name'], 40)
            observation = self.observations.get(uid)
            if observation and observation['key'] == key and (now - observation['last']).total_seconds() <= 45:
                elapsed = max(0, int((now - observation['since']).total_seconds()))
                time_text = f'observed {elapsed // 3600}h {(elapsed % 3600) // 60}m {elapsed % 60}s'
            else:
                time_text = 'join time unavailable'
            roster.append(f'• **{display_name}** (@{name}) — {time_text}')
        roster_text = '\n'.join(roster[:25]) or 'No player identities were shared.'
        if len(roster) > 25:
            roster_text += f'\n… {len(roster) - 25} more confirmed players.'
        # Discord field limits: keep the roster split into at most four fields.
        chunks, current = [], ''
        for line in roster_text.splitlines():
            if len(current) + len(line) + 1 > 1000:
                chunks.append(current)
                current = ''
            current += ('\n' if current else '') + line
        if current:
            chunks.append(current)
        for index, chunk in enumerate(chunks[:4]):
            embed.add_field(name='Confirmed players (partial roster)' if index == 0 else 'Players continued', value=chunk, inline=False)
        footer = 'Partial roster • Times are observed by the bot, not actual join times.'
        if note:
            footer += ' ' + note
        embed.set_footer(text=footer)
        return embed


    def build_pages(self, target, presence, server, server_type, players, note=None):
        ordered = sorted(players.items(), key=lambda pair: pair[1].get('name', '').lower())
        groups = [dict(ordered[index:index + 25]) for index in range(0, len(ordered), 25)] or [{}]
        pages = []
        for index, group in enumerate(groups):
            embed = self.build_embed(target, presence, server, server_type, group, note)
            footer = embed.footer.text or ''
            embed.set_footer(text=f'Page {index + 1}/{len(groups)} • {len(players)} confirmed players • {footer}')
            pages.append(embed)
        return pages


class RobloxServerReportView(discord.ui.View):
    """Page through all confirmed names while retaining the server join link."""
    def __init__(self, pages, join_url):
        super().__init__(timeout=600)
        self.pages = pages
        self.page = 0
        if join_url:
            self.add_item(discord.ui.Button(label='Join server', emoji='🎮',
                                           style=discord.ButtonStyle.link, url=join_url))
        if len(pages) <= 1:
            self.remove_item(self.previous_page)
            self.remove_item(self.next_page)
        self._update_controls()

    def _update_controls(self):
        self.previous_page.disabled = self.page == 0
        self.next_page.disabled = self.page >= len(self.pages) - 1

    async def _move(self, interaction, delta):
        self.page = min(max(self.page + delta, 0), len(self.pages) - 1)
        self._update_controls()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)

    @discord.ui.button(label='Previous', style=discord.ButtonStyle.secondary)
    async def previous_page(self, interaction, button):
        await self._move(interaction, -1)

    @discord.ui.button(label='Next', style=discord.ButtonStyle.secondary)
    async def next_page(self, interaction, button):
        await self._move(interaction, 1)
