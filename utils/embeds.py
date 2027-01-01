from __future__ import annotations

import datetime

import discord

from config import EMBED_COLOR_ONLINE, EMBED_COLOR_OFFLINE, NOTIFY_BUTTON_PREFIX, DEFAULT_BEDROCK_PORT
from database import ServerRecord
from localization import t
from utils.mcstatus_helper import PingResult


def build_status_embed(server: ServerRecord, ping: PingResult, lang: str) -> discord.Embed:
    if ping.online:
        color = EMBED_COLOR_ONLINE
        status_text = f"🟢 {t(lang, 'status_online')}"
    else:
        color = EMBED_COLOR_OFFLINE
        status_text = f"🔴 {t(lang, 'status_offline')}"

    embed = discord.Embed(title=f"🖥️ {server.name}", color=color)
    embed.add_field(name=f"📶 {t(lang, 'field_status')}", value=status_text, inline=True)

    if ping.online:
        support_bits = []
        if ping.java_supported:
            support_bits.append("☕ Java")
        if ping.bedrock_supported:
            support_bits.append("📡 Bedrock")
        embed.add_field(
            name=t(lang, "field_support"),
            value=" + ".join(support_bits) if support_bits else t(lang, "unknown"),
            inline=True,
        )
        embed.add_field(
            name=f"👥 {t(lang, 'field_players')}",
            value=f"{ping.total_players_online}/{ping.total_players_max}",
            inline=True,
        )

        # Java details
        if ping.java_supported:
            embed.add_field(name=f"☕ {t(lang, 'field_java')}", value=f"`{ping.java_ip}`", inline=True)
            embed.add_field(
                name=f"👤 {t(lang, 'field_java_players')}",
                value=f"{ping.java_players_online}/{ping.java_players_max}",
                inline=True,
            )
            embed.add_field(name="\u200b", value="\u200b", inline=True)  # row spacer

        # Bedrock details
        if ping.bedrock_supported:
            embed.add_field(name=f"📡 {t(lang, 'field_bedrock')}", value=f"`{ping.bedrock_ip}`", inline=True)
            embed.add_field(
                name=f"👤 {t(lang, 'field_bedrock_players')}",
                value=f"{ping.bedrock_players_online}/{ping.bedrock_players_max}",
                inline=True,
            )
            embed.add_field(name="\u200b", value="\u200b", inline=True)  # row spacer

        version = ping.java_version or ping.bedrock_version or t(lang, "unknown")
        embed.add_field(name=f"🏷️ {t(lang, 'field_version')}", value=version, inline=True)

        motd = (ping.java_motd or ping.bedrock_motd or "").strip() or t(lang, "unknown")
        embed.add_field(name=f"📝 {t(lang, 'field_motd')}", value=motd[:1024], inline=False)

        mods_text = ", ".join(ping.mods) if ping.mods else t(lang, "none")
        embed.add_field(name=f"🧩 {t(lang, 'field_mods')}", value=mods_text[:1024], inline=False)
    else:
        embed.add_field(name=f"☕ {t(lang, 'field_java')}", value=f"`{server.host}`", inline=True)
        bedrock_host = server.bedrock_host or server.host
        bedrock_port = server.port or DEFAULT_BEDROCK_PORT
        embed.add_field(
            name=f"📡 {t(lang, 'field_bedrock')}",
            value=f"`{bedrock_host}:{bedrock_port}`",
            inline=True,
        )

    embed.set_footer(text=f"⏱️ {t(lang, 'footer_updated')}")
    embed.timestamp = datetime.datetime.now(datetime.timezone.utc)
    return embed


class NotifyToggleView(discord.ui.View):
    """Persistent view attached to a server's status embed while it is
    offline. Lets any member subscribe/unsubscribe to a DM the moment the
    server comes back online. Registered as a persistent view in bot.py so
    it keeps working across restarts."""

    def __init__(self, server_id: int | None = None):
        super().__init__(timeout=None)
        custom_id = f"{NOTIFY_BUTTON_PREFIX}:{server_id}" if server_id is not None else f"{NOTIFY_BUTTON_PREFIX}:dynamic"
        self.notify_button.custom_id = custom_id

    @discord.ui.button(label="🔔 Notify When Online", style=discord.ButtonStyle.primary)
    async def notify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot = interaction.client
        try:
            server_id = int(interaction.data["custom_id"].split(":")[1])
        except (KeyError, ValueError, IndexError):
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return

        server = await bot.db.get_server_by_id(server_id)
        if server is None:
            await interaction.response.send_message("This server no longer exists.", ephemeral=True)
            return

        user_lang = await bot.db.get_user_language(interaction.user.id)
        enabled = await bot.db.toggle_notify(server_id, interaction.user.id)

        key = "notify_enabled" if enabled else "notify_disabled"
        await interaction.response.send_message(t(user_lang, key, name=server.name), ephemeral=True)
