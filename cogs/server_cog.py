from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

import logging

from localization import t, normalize_language_choice, SUPPORTED_LANGUAGES
from utils.monitor import refresh_server
from utils.permissions import can_manage_servers


log = logging.getLogger("mc-monitor")

LANGUAGE_CHOICES = [
    app_commands.Choice(name="English", value="English"),
    app_commands.Choice(name="عربي", value="عربي"),
]


async def require_management_permission(interaction: discord.Interaction) -> bool:
    bot = interaction.client
    if not isinstance(interaction.user, discord.Member):
        return False
    if await can_manage_servers(bot, interaction.user):
        return True
    lang = await bot.db.get_user_language(interaction.user.id)
    await interaction.response.send_message(t(lang, "no_permission"), ephemeral=True)
    return False


class ServerCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _delete_status_message(self, server) -> None:
        """Best-effort: delete a server's old status embed message."""
        if server.status_channel_id and server.status_message_id:
            channel = self.bot.get_channel(server.status_channel_id)
            if channel:
                try:
                    msg = await channel.fetch_message(server.status_message_id)
                    await msg.delete()
                except discord.HTTPException:
                    pass

    # ------------------------------------------------------------------ /server
    @app_commands.command(name="server", description="Add a Minecraft server to monitor.")
    @app_commands.describe(
        name="A short name to identify this server",
        ip="Server IP or hostname (used for Java; also used for Bedrock unless ip2 is given)",
        ip2="Bedrock IP (optional — only needed if Bedrock runs on a different IP than Java)",
        port="Bedrock port (optional, defaults to 19132). Java always uses the default 25565.",
        channel="Channel to post the live status embed in (defaults to this channel)",
    )
    @app_commands.guild_only()
    async def server(
        self,
        interaction: discord.Interaction,
        name: str,
        ip: str,
        ip2: str | None = None,
        port: int | None = None,
        channel: discord.TextChannel | None = None,
    ):
        if not await require_management_permission(interaction):
            return

        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        existing = await self.bot.db.get_server(interaction.guild_id, name)
        if existing:
            await interaction.response.send_message(
                t(user_lang, "server_exists", name=name), ephemeral=True
            )
            return

        await interaction.response.defer(thinking=True, ephemeral=True)

        target_channel = channel or interaction.channel
        record = await self.bot.db.add_server(
            guild_id=interaction.guild_id,
            name=name,
            host=ip,
            bedrock_host=ip2,
            port=port,
            status_channel_id=target_channel.id,
            created_by=interaction.user.id,
        )

        # Immediately ping + post the embed rather than waiting for the
        # next scheduled tick.
        try:
            await refresh_server(self.bot, record)
        except Exception:
            log.exception("Initial refresh failed for %s", name)

        await interaction.followup.send(
            t(user_lang, "server_added", name=name), ephemeral=True
        )

    # ------------------------------------------------------------- /server-edit
    @app_commands.command(name="server-edit", description="Edit a previously added Minecraft server.")
    @app_commands.describe(
        name="The current name of the server to edit",
        new_name="New name for the server (optional)",
        ip="New Java/primary IP or hostname (optional)",
        ip2="New Bedrock IP, if different from the primary IP (optional)",
        port="New Bedrock port (optional)",
        channel="New channel for the status embed (optional)",
    )
    @app_commands.guild_only()
    async def server_edit(
        self,
        interaction: discord.Interaction,
        name: str,
        new_name: str | None = None,
        ip: str | None = None,
        ip2: str | None = None,
        port: int | None = None,
        channel: discord.TextChannel | None = None,
    ):
        if not await require_management_permission(interaction):
            return

        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        server = await self.bot.db.get_server(interaction.guild_id, name)
        if not server:
            await interaction.response.send_message(
                t(user_lang, "server_not_found", name=name), ephemeral=True
            )
            return

        if new_name and new_name.lower() != server.name.lower():
            if await self.bot.db.get_server(interaction.guild_id, new_name):
                await interaction.response.send_message(
                    t(user_lang, "server_exists", name=new_name), ephemeral=True
                )
                return

        updates = {}
        if new_name:
            updates["name"] = new_name
        if ip:
            updates["host"] = ip
        if ip2:
            updates["bedrock_host"] = ip2
        if port:
            updates["port"] = port
        if channel:
            await self._delete_status_message(server)
            updates["status_channel_id"] = channel.id
            updates["status_message_id"] = None  # force a fresh embed in the new channel

        if updates:
            await self.bot.db.edit_server(server.id, **updates)

        await interaction.response.send_message(
            t(user_lang, "server_edited", name=new_name or name), ephemeral=True
        )

        refreshed = await self.bot.db.get_server_by_id(server.id)
        await refresh_server(self.bot, refreshed)

    # ----------------------------------------------------------- /server-remove
    @app_commands.command(name="server-remove", description="Remove a monitored Minecraft server.")
    @app_commands.describe(name="The name of the server to remove")
    @app_commands.guild_only()
    async def server_remove(self, interaction: discord.Interaction, name: str):
        if not await require_management_permission(interaction):
            return

        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        server = await self.bot.db.get_server(interaction.guild_id, name)
        if not server:
            await interaction.response.send_message(
                t(user_lang, "server_not_found", name=name), ephemeral=True
            )
            return

        await self._delete_status_message(server)

        await self.bot.db.remove_server(server.id)
        await interaction.response.send_message(
            t(user_lang, "server_removed", name=name), ephemeral=True
        )

    # ------------------------------------------------------------------- /list
    @app_commands.command(name="list", description="List all Minecraft servers configured in this Discord server.")
    @app_commands.guild_only()
    async def list_servers(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        servers = await self.bot.db.list_servers(interaction.guild_id)

        if not servers:
            await interaction.followup.send(t(user_lang, "list_empty"), ephemeral=True)
            return

        embed = discord.Embed(title=t(user_lang, "list_title"), color=discord.Color.blurple())
        for s in servers:
            status_emoji = "🟢" if s.last_online else "🔴"
            channel_mention = f"<#{s.status_channel_id}>" if s.status_channel_id else "—"
            members_mention = f"<#{s.members_channel_id}>" if s.members_channel_id else "—"
            ip_line = f"☕ `{s.host}`"
            if s.bedrock_host or s.port:
                ip_line += f"\n📡 `{s.bedrock_host or s.host}:{s.port or 19132}`"
            embed.add_field(
                name=f"{status_emoji} {s.name}",
                value=f"{ip_line}\n"
                      f"Status: {channel_mention} | Members: {members_mention} | Lang: {s.language}",
                inline=False,
            )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ---------------------------------------------------------- /server-language
    @app_commands.command(name="server-language", description="Set the language used for a server's monitoring messages.")
    @app_commands.describe(name="The server to change", language="Language for public monitoring messages")
    @app_commands.choices(language=LANGUAGE_CHOICES)
    @app_commands.guild_only()
    async def server_language(
        self, interaction: discord.Interaction, name: str, language: app_commands.Choice[str]
    ):
        if not await require_management_permission(interaction):
            return

        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        server = await self.bot.db.get_server(interaction.guild_id, name)
        if not server:
            await interaction.response.send_message(
                t(user_lang, "server_not_found", name=name), ephemeral=True
            )
            return

        lang_code = normalize_language_choice(language.value)
        if not lang_code:
            await interaction.response.send_message(t(user_lang, "invalid_language"), ephemeral=True)
            return

        await self.bot.db.edit_server(server.id, language=lang_code)
        await interaction.response.send_message(
            t(user_lang, "language_set_server", name=name, lang=language.value), ephemeral=True
        )

        refreshed = await self.bot.db.get_server_by_id(server.id)
        await refresh_server(self.bot, refreshed)

    # --------------------------------------------------------------- /permissions
    @app_commands.command(name="permissions", description="Allow a role to add and manage Minecraft servers.")
    @app_commands.describe(role="The role to grant server-management permission to")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def permissions_cmd(self, interaction: discord.Interaction, role: discord.Role):
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            user_lang = await self.bot.db.get_user_language(interaction.user.id)
            await interaction.response.send_message(t(user_lang, "no_permission"), ephemeral=True)
            return

        await self.bot.db.add_permission_role(interaction.guild_id, role.id)
        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        await interaction.response.send_message(
            t(user_lang, "permission_added", role=role.mention), ephemeral=True
        )

    # Autocomplete helpers so users pick an existing server name rather than
    # typing it from scratch.
    async def _autocomplete_server_names(self, interaction: discord.Interaction, current: str):
        servers = await self.bot.db.list_servers(interaction.guild_id)
        return [
            app_commands.Choice(name=s.name, value=s.name)
            for s in servers if current.lower() in s.name.lower()
        ][:25]

    @server_edit.autocomplete("name")
    async def server_edit_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._autocomplete_server_names(interaction, current)

    @server_remove.autocomplete("name")
    async def server_remove_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._autocomplete_server_names(interaction, current)

    @server_language.autocomplete("name")
    async def server_language_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._autocomplete_server_names(interaction, current)


async def setup(bot: commands.Bot):
    await bot.add_cog(ServerCog(bot))
