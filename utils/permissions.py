"""Shared permission check: who may add/edit/remove monitored servers."""
import discord


async def can_manage_servers(bot, member: discord.Member) -> bool:
    if member.guild_permissions.administrator:
        return True
    allowed_roles = await bot.db.get_permission_roles(member.guild.id)
    if not allowed_roles:
        # No custom roles configured yet -> fall back to Manage Server perm.
        return member.guild_permissions.manage_guild
    member_role_ids = {r.id for r in member.roles}
    return bool(member_role_ids.intersection(allowed_roles))
