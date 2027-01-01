import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

from cogs.roblox import RobloxCog

SERVER_A = '12345678-1234-4234-8234-123456789abc'
SERVER_B = '87654321-4321-4321-8321-cba987654321'


class ServerLinksTest(unittest.TestCase):
    def test_mobile_handoff_and_fallback_target_same_exact_server(self):
        url = RobloxCog._server_join_url({'userPresenceType': 2, 'placeId': 123,
                                         'rootPlaceId': 999, 'gameId': SERVER_A})
        parsed = urlsplit(url)
        self.assertEqual(parsed.netloc, 'ro.blox.com')
        self.assertEqual(parsed.path, '/Ebh5')
        outer = parse_qs(parsed.query)
        expected = {'placeId': ['123'], 'gameInstanceId': [SERVER_A]}
        native = outer['af_dp'][0]
        fallback = outer['af_web_dp'][0]
        self.assertTrue(native.startswith('roblox://'))
        self.assertEqual(parse_qs(native.removeprefix('roblox://')), expected)
        self.assertEqual(urlsplit(fallback).path, '/games/start')
        self.assertEqual(parse_qs(urlsplit(fallback).query), expected)
        self.assertNotIn('userId', url)

    def test_hidden_or_invalid_details_do_not_create_a_server_link(self):
        base = {'userPresenceType': 2, 'placeId': 123, 'gameId': SERVER_A}
        for overrides in ({'placeId': None}, {'gameId': None}, {'gameId': ''},
                          {'gameId': 'invalid'}, {'placeId': -1}, {'placeId': True},
                          {'placeId': '123&userId=1'}, {'userPresenceType': 0},
                          {'userPresenceType': 1}):
            with self.subTest(overrides=overrides):
                self.assertIsNone(RobloxCog._server_join_url(base | overrides))
        self.assertIsNone(RobloxCog._server_join_url(
            {'userPresenceType': 2, 'rootPlaceId': 999, 'gameId': SERVER_A}))


class ServerButtonTest(unittest.IsolatedAsyncioTestCase):
    async def test_server_hop_refreshes_button_and_hidden_details_remove_it(self):
        message = SimpleNamespace(id=20, edit=AsyncMock())
        channel = SimpleNamespace(get_partial_message=lambda _: message)
        cog = RobloxCog(SimpleNamespace(get_channel=lambda _: channel))
        watch = {'channel_id': 10, 'status_message_id': 20, 'roblox_name': 'Test', 'roblox_id': 42}
        presence = {'userPresenceType': 2, 'placeId': 123, 'gameId': SERVER_A}
        for instance in (SERVER_A, SERVER_B, None):
            await cog._announce(watch, presence | {'gameId': instance}, None, None, [])
            result = message.edit.call_args.kwargs
            if instance:
                button = result['view'].children[0]
                self.assertEqual(button.label, 'Join server')
                params = parse_qs(urlsplit(button.url).query)
                native = params['af_dp'][0]
                self.assertEqual(parse_qs(native.removeprefix('roblox://'))['gameInstanceId'], [instance])
                self.assertNotIn('userId', button.url)
            else:
                self.assertIsNone(result['view'])
                self.assertTrue(any(f.name == 'Server link unavailable' for f in result['embed'].fields))
        await cog._announce(watch, presence, None, None, [], offline=True)
        self.assertIsNone(message.edit.call_args.kwargs['view'])


if __name__ == '__main__':
    unittest.main()
