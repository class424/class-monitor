from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from localization import t, normalize_language_choice

LANGUAGE_CHOICES = [
    app_commands.Choice(name="English", value="English"),
    app_commands.Choice(name="عربي", value="عربي"),
]


class SettingsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="language",
        description="Set the language for your own bot replies and DMs.",
    )
    @app_commands.describe(language="Language for your ephemeral replies and DM notifications")
    @app_commands.choices(language=LANGUAGE_CHOICES)
    async def language(self, interaction: discord.Interaction, language: app_commands.Choice[str]):
        lang_code = normalize_language_choice(language.value)
        if not lang_code:
            await interaction.response.send_message(t("en", "invalid_language"), ephemeral=True)
            return

        await self.bot.db.set_user_language(interaction.user.id, lang_code)
        await interaction.response.send_message(
            t(lang_code, "language_set_user", lang=language.value), ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(SettingsCog(bot))
