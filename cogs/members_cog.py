from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from localization import t
from utils.permissions import can_manage_servers


class MembersCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="members",
        description="Post join/leave notifications for a server's players in a channel.",
    )
    @app_commands.describe(
        name="The monitored server to track player joins/leaves for",
        channel="Channel to post join/leave notifications in",
    )
    @app_commands.guild_only()
    async def members(self, interaction: discord.Interaction, name: str, channel: discord.TextChannel):
        if not isinstance(interaction.user, discord.Member):
            return
        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        if not await can_manage_servers(self.bot, interaction.user):
            await interaction.response.send_message(t(user_lang, "no_permission"), ephemeral=True)
            return

        server = await self.bot.db.get_server(interaction.guild_id, name)
        if not server:
            await interaction.response.send_message(
                t(user_lang, "server_not_found", name=name), ephemeral=True
            )
            return

        await self.bot.db.edit_server(server.id, members_channel_id=channel.id)
        await interaction.response.send_message(
            t(user_lang, "members_set", name=name, channel=channel.mention), ephemeral=True
        )

    @app_commands.command(
        name="members-remove",
        description="Stop posting join/leave notifications for a server.",
    )
    @app_commands.describe(name="The monitored server to stop tracking joins/leaves for")
    @app_commands.guild_only()
    async def members_remove(self, interaction: discord.Interaction, name: str):
        if not isinstance(interaction.user, discord.Member):
            return
        user_lang = await self.bot.db.get_user_language(interaction.user.id)
        if not await can_manage_servers(self.bot, interaction.user):
            await interaction.response.send_message(t(user_lang, "no_permission"), ephemeral=True)
            return

        server = await self.bot.db.get_server(interaction.guild_id, name)
        if not server:
            await interaction.response.send_message(
                t(user_lang, "server_not_found", name=name), ephemeral=True
            )
            return

        if not server.members_channel_id:
            await interaction.response.send_message(
                t(user_lang, "members_not_set", name=name), ephemeral=True
            )
            return

        await self.bot.db.edit_server(server.id, members_channel_id=None)
        await interaction.response.send_message(
            t(user_lang, "members_removed", name=name), ephemeral=True
        )

    async def _autocomplete(self, interaction: discord.Interaction, current: str):
        servers = await self.bot.db.list_servers(interaction.guild_id)
        return [
            app_commands.Choice(name=s.name, value=s.name)
            for s in servers if current.lower() in s.name.lower()
        ][:25]

    @members.autocomplete("name")
    async def members_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._autocomplete(interaction, current)

    @members_remove.autocomplete("name")
    async def members_remove_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._autocomplete(interaction, current)


async def setup(bot: commands.Bot):
    await bot.add_cog(MembersCog(bot))
