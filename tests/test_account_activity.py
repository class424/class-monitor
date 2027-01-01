import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from cogs.roblox import RobloxCog


def response_context(data):
    response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value=data))
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)
    return context


class AccountActivityTest(unittest.IsolatedAsyncioTestCase):
    async def test_both_account_requests_use_only_configured_proxy(self):
        cog = RobloxCog(SimpleNamespace())
        cog.session = SimpleNamespace(get=MagicMock(side_effect=[
            response_context({'id': 123}),
            response_context({'value': {'countryName': 'Netherlands'}}),
        ]))
        with patch('config.ROBLOX_COOKIE', 'test-cookie'), patch('config.ROBLOX_PROXY', 'http://127.0.0.1:25345'):
            self.assertEqual(await cog._check_account_location(), 'Netherlands')
        self.assertEqual(cog.session.get.call_count, 2)
        for call in cog.session.get.call_args_list:
            self.assertEqual(call.kwargs['proxy'], 'http://127.0.0.1:25345')

    async def test_missing_proxy_never_sends_account_requests(self):
        cog = RobloxCog(SimpleNamespace())
        cog.session = SimpleNamespace(get=MagicMock())
        with patch('config.ROBLOX_COOKIE', 'test-cookie'), patch('config.ROBLOX_PROXY', None):
            with self.assertRaises(RuntimeError):
                await cog._check_account_location()
        cog.session.get.assert_not_called()

    async def test_rejected_cookie_stops_account_loop(self):
        cog = RobloxCog(SimpleNamespace())
        error = aiohttp.ClientResponseError(MagicMock(), (), status=401)
        cog._check_account_location = AsyncMock(side_effect=error)
        with patch.object(cog.account_activity, 'stop') as stop:
            await cog.account_activity.coro(cog)
        stop.assert_called_once()


if __name__ == '__main__':
    unittest.main()
