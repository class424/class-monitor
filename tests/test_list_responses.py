import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from cogs.server_cog import ServerCog
from cogs.roblox import RobloxCog


class ListResponsesTest(unittest.IsolatedAsyncioTestCase):
    async def check_command(self, cog_class, command_name, query_name, rows):
        response = SimpleNamespace(defer=AsyncMock())
        interaction = SimpleNamespace(
            response=response,
            followup=SimpleNamespace(send=AsyncMock()),
            user=SimpleNamespace(id=1), guild_id=2,
        )

        async def slow_language(user_id):
            response.defer.assert_awaited_once_with(thinking=True, ephemeral=True)
            # Database work can exceed Discord's initial response deadline.
            await asyncio.sleep(3.1)
            return 'en'

        db = SimpleNamespace(get_user_language=AsyncMock(side_effect=slow_language))
        setattr(db, query_name, AsyncMock(return_value=rows))
        cog = cog_class(SimpleNamespace(db=db))
        command = getattr(cog_class, command_name)
        await command.callback(cog, interaction)
        interaction.followup.send.assert_awaited_once()
        self.assertTrue(interaction.followup.send.call_args.kwargs['ephemeral'])
        if rows:
            self.assertIn('embed', interaction.followup.send.call_args.kwargs)
        else:
            self.assertTrue(interaction.followup.send.call_args.args[0])

    async def test_empty_and_populated_lists_with_slow_database(self):
        server = SimpleNamespace(last_online=True, status_channel_id=3,
                                 members_channel_id=None, host='example.test',
                                 bedrock_host=None, port=None, name='Test', language='en')
        watch = {'last_online': True, 'ping_id': None, 'roblox_name': 'Test', 'channel_id': 3}
        await asyncio.gather(
            self.check_command(ServerCog, 'list_servers', 'list_servers', []),
            self.check_command(ServerCog, 'list_servers', 'list_servers', [server]),
            self.check_command(RobloxCog, 'rbx_list', 'list_roblox_watches', []),
            self.check_command(RobloxCog, 'rbx_list', 'list_roblox_watches', [watch]),
        )


if __name__ == '__main__':
    unittest.main()
