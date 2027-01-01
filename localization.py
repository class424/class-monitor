"""
Simple localization layer.

Two independent language settings exist in this bot:
  - "server language"  -> stored per tracked Minecraft server, controls the
    status embed / join-leave messages posted publicly for that server.
  - "user language"    -> stored per Discord user, controls ephemeral slash
    command replies and DM notifications sent to that user.

Both draw from the same STRINGS table below, keyed by language code
("en" / "ar").
"""

SUPPORTED_LANGUAGES = {
    "English": "en",
    "عربي": "ar",
    "en": "en",
    "ar": "ar",
}

STRINGS = {
    "en": {
        "server_added": "Server **{name}** was added and is now being monitored.",
        "server_exists": "A server named **{name}** already exists in this Discord server.",
        "server_not_found": "No server named **{name}** was found.",
        "server_removed": "Server **{name}** has been removed.",
        "server_edited": "Server **{name}** has been updated.",
        "no_permission": "You don't have permission to manage Minecraft servers. Ask an admin to grant you a role via `/permissions`.",
        "list_empty": "No Minecraft servers are configured in this Discord server yet.",
        "list_title": "Monitored Minecraft Servers",
        "language_set_user": "Your personal bot language has been set to **{lang}**.",
        "language_set_server": "Monitoring messages for **{name}** will now be shown in **{lang}**.",
        "permission_added": "Members with the role {role} can now add and manage Minecraft servers.",
        "notify_enabled": "🔔 You'll get a DM when **{name}** comes back online.",
        "notify_disabled": "🔕 You won't be notified when **{name}** comes back online.",
        "notify_dm": "🟢 **{name}** is back online!",
        "player_joined": "🟢 **{player}** joined **{name}** ({online}/{max})",
        "player_left": "🔴 **{player}** left **{name}** ({online}/{max})",
        "members_set": "Join/leave notifications for **{name}** will be posted in {channel}.",
        "members_removed": "Join/leave notifications for **{name}** have been turned off.",
        "members_not_set": "**{name}** doesn't have join/leave notifications enabled.",
        "invalid_language": "Please choose either `English` or `عربي`.",
        "status_online": "Online",
        "status_offline": "Offline",
        "field_status": "Status",
        "field_java": "Java IP",
        "field_bedrock": "Bedrock IP",
        "field_players": "Total Players",
        "field_java_players": "Java Players",
        "field_bedrock_players": "Bedrock Players",
        "field_motd": "MOTD",
        "field_version": "Version",
        "field_mods": "Client Mods Required",
        "field_support": "Protocol Support",
        "none": "None",
        "unknown": "Unknown",
        "notify_button": "🔔 Notify When Online",
        "notify_button_disable": "🔕 Cancel Notification",
        "footer_updated": "Last updated",
        "rbx_added": "Now watching **{user}**. I'll post in {channel} when they come online{ping}.",
        "rbx_updated": "Updated the watch for **{user}**: posting in {channel}{ping}.",
        "rbx_removed": "Stopped watching **{user}**.",
        "rbx_not_found": "**{user}** isn't being watched in this server.",
        "rbx_user_not_found": "No Roblox user named **{user}** was found.",
        "rbx_api_error": "Couldn't get {user}'s status from Roblox right now (see the bot log; Roblox may require a ROBLOX_COOKIE). Try again in a bit.",
        "rbx_list_empty": "No Roblox users are being watched in this server.",
        "rbx_list_title": "Watched Roblox Users",
        "rbx_online": "🟢 **{user}** is now online on Roblox!",
        "rbx_in_game": "🟢 **{user}** is now online on Roblox, playing **{game}**!",
        "rbx_bad_channel": "I can't send messages in {channel}.",
    },
    "ar": {
        "server_added": "تمت إضافة السيرفر **{name}** وجاري مراقبته الآن.",
        "server_exists": "يوجد بالفعل سيرفر باسم **{name}** في هذا السيرفر.",
        "server_not_found": "لم يتم العثور على سيرفر باسم **{name}**.",
        "server_removed": "تمت إزالة السيرفر **{name}**.",
        "server_edited": "تم تحديث السيرفر **{name}**.",
        "no_permission": "ليس لديك صلاحية لإدارة سيرفرات ماينكرافت. اطلب من المسؤول منحك رتبة عبر `/permissions`.",
        "list_empty": "لا توجد سيرفرات ماينكرافت مضافة في هذا السيرفر بعد.",
        "list_title": "سيرفرات ماينكرافت المراقبة",
        "language_set_user": "تم تعيين لغتك الشخصية للبوت إلى **{lang}**.",
        "language_set_server": "ستظهر رسائل مراقبة **{name}** الآن باللغة **{lang}**.",
        "permission_added": "يمكن الآن لأصحاب رتبة {role} إضافة وإدارة سيرفرات ماينكرافت.",
        "notify_enabled": "🔔 سيتم إرسال رسالة خاصة لك عند عودة **{name}** للاتصال.",
        "notify_disabled": "🔕 لن يتم إشعارك عند عودة **{name}** للاتصال.",
        "notify_dm": "🟢 **{name}** عاد للاتصال الآن!",
        "player_joined": "🟢 انضم **{player}** إلى **{name}** ({online}/{max})",
        "player_left": "🔴 غادر **{player}** من **{name}** ({online}/{max})",
        "members_set": "سيتم نشر إشعارات الانضمام والمغادرة لسيرفر **{name}** في {channel}.",
        "members_removed": "تم إيقاف إشعارات الانضمام والمغادرة لسيرفر **{name}**.",
        "members_not_set": "لا توجد إشعارات انضمام/مغادرة مفعّلة لسيرفر **{name}**.",
        "invalid_language": "الرجاء اختيار `English` أو `عربي`.",
        "status_online": "متصل",
        "status_offline": "غير متصل",
        "field_status": "الحالة",
        "field_java": "عنوان Java",
        "field_bedrock": "عنوان Bedrock",
        "field_players": "إجمالي اللاعبين",
        "field_java_players": "لاعبو Java",
        "field_bedrock_players": "لاعبو Bedrock",
        "field_motd": "رسالة السيرفر",
        "field_version": "الإصدار",
        "field_mods": "المودات المطلوبة",
        "field_support": "البروتوكولات المدعومة",
        "none": "لا يوجد",
        "unknown": "غير معروف",
        "notify_button": "🔔 إشعاري عند العودة للاتصال",
        "notify_button_disable": "🔕 إلغاء الإشعار",
        "footer_updated": "آخر تحديث",
        "rbx_added": "تتم الآن مراقبة **{user}**. سأرسل في {channel} عندما يتصل{ping}.",
        "rbx_updated": "تم تحديث مراقبة **{user}**: الإرسال في {channel}{ping}.",
        "rbx_removed": "تم إيقاف مراقبة **{user}**.",
        "rbx_not_found": "**{user}** غير مُراقَب في هذا السيرفر.",
        "rbx_user_not_found": "لم يتم العثور على لاعب روبلوكس باسم **{user}**.",
        "rbx_api_error": "تعذر جلب حالة {user} من روبلوكس الآن (راجع سجل البوت؛ قد يتطلب روبلوكس ROBLOX_COOKIE). حاول لاحقاً.",
        "rbx_list_empty": "لا يوجد لاعبو روبلوكس تحت المراقبة في هذا السيرفر.",
        "rbx_list_title": "لاعبو روبلوكس المراقبون",
        "rbx_online": "🟢 **{user}** متصل الآن على روبلوكس!",
        "rbx_in_game": "🟢 **{user}** متصل الآن على روبلوكس ويلعب **{game}**!",
        "rbx_bad_channel": "لا أستطيع الإرسال في {channel}.",
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    lang = lang if lang in STRINGS else "en"
    template = STRINGS[lang].get(key) or STRINGS["en"].get(key, key)
    return template.format(**kwargs)


def normalize_language_choice(value: str) -> str | None:
    """Map a user-facing choice ('English'/'عربي') to a language code, or
    None if it isn't recognized."""
    return SUPPORTED_LANGUAGES.get(value)
