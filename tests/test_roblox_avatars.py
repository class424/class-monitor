import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image
from utils.roblox_avatars import render_avatar_grid, fetch_server_avatar_grid, fetch_player_avatar_grid
from cogs.roblox import RobloxCog

A = '12345678-1234-4234-8234-123456789abc'
PRESENCE = {'userPresenceType': 2, 'placeId': 123, 'gameId': A}
PROFILE = {'id': 1, 'name': 'ExampleUser', 'displayName': 'Example Display'}


def png(color):
    data = BytesIO()
    Image.new('RGB', (150, 150), color).save(data, format='PNG')
    return data.getvalue()


def context(response):
    manager = MagicMock()
    manager.__aenter__ = AsyncMock(return_value=response)
    manager.__aexit__ = AsyncMock(return_value=False)
    return manager


class AvatarGridTest(unittest.TestCase):
    def test_five_small_avatars_per_row(self):
        images = [png((index * 30, 0, 0)) for index in range(6)]
        grid, count = render_avatar_grid(images)
        self.assertEqual(count, 6)
        with Image.open(grid) as result:
            self.assertEqual(result.size, (360, 150))
            self.assertEqual(result.getpixel((8 + 4 * 70 + 32, 8 + 32)), (120, 0, 0))
            self.assertEqual(result.getpixel((8 + 32, 8 + 70 + 32)), (150, 0, 0))

    def test_bad_images_get_placeholders_without_dropping_other_avatars(self):
        grid, count = render_avatar_grid([png('red'), b'broken', None])
        self.assertEqual(count, 1)
        self.assertIsNotNone(grid)
        self.assertEqual(render_avatar_grid([None, b'broken']), (None, 0))
        self.assertEqual(render_avatar_grid([]), (None, 0))


class AvatarFetchTest(unittest.IsolatedAsyncioTestCase):
    async def test_tokens_are_batched_and_cdn_download_has_no_cookie_headers(self):
        api_response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value={
            'data': [{'requestId': 'avatar-0', 'state': 'Completed', 'targetId': 0,
                      'imageUrl': 'https://tr.rbxcdn.com/avatar.png'}],
        }))
        api = SimpleNamespace(post=MagicMock(return_value=context(api_response)))
        async def chunks(size):
            yield png('blue')
        image_response = SimpleNamespace(status=200, raise_for_status=MagicMock(),
                                         content=SimpleNamespace(iter_chunked=chunks))
        downloads = SimpleNamespace(get=MagicMock(return_value=context(image_response)))
        with patch('utils.roblox_avatars.aiohttp.ClientSession', return_value=context(downloads)) as factory:
            grid, count, returned = await fetch_server_avatar_grid(api, {'playerTokens': ['token', 'token']}, 'http://localhost:25345')
        self.assertIsNotNone(grid)
        self.assertEqual((count, returned), (1, 1))
        self.assertNotIn('headers', factory.call_args.kwargs)
        payload = api.post.call_args.kwargs['json']
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]['targetId'], 0)
        self.assertEqual(api.post.call_args.kwargs['proxy'], 'http://localhost:25345')
        self.assertFalse(downloads.get.call_args.kwargs['allow_redirects'])

    async def test_untrusted_image_host_is_not_downloaded(self):
        api_response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value={
            'data': [{'requestId': 'avatar-0', 'state': 'Completed', 'imageUrl': 'https://example.com/avatar.png'}],
        }))
        api = SimpleNamespace(post=MagicMock(return_value=context(api_response)))
        with patch('utils.roblox_avatars.aiohttp.ClientSession') as factory:
            self.assertEqual(await fetch_server_avatar_grid(api, {'playerTokens': ['token']}, None), (None, 0, 1))
        factory.assert_not_called()

    async def test_empty_server_never_requests_thumbnails(self):
        api = SimpleNamespace(post=MagicMock())
        self.assertEqual(await fetch_server_avatar_grid(api, {}, None), (None, 0, 0))
        api.post.assert_not_called()


class PlayerAvatarFetchTest(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_requests_only_confirmed_ids_through_proxy(self):
        api_response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value={
            'data': [{'targetId': 42, 'state': 'Completed', 'imageUrl': 'https://tr.rbxcdn.com/friend.png'},
                     {'targetId': 99, 'state': 'Completed', 'imageUrl': 'https://tr.rbxcdn.com/unrequested.png'}],
        }))
        api = SimpleNamespace(get=MagicMock(return_value=context(api_response)))
        result = (BytesIO(png('blue')), 1, 1)
        with patch('utils.roblox_avatars._download_avatar_urls', new=AsyncMock(return_value=result)) as download:
            self.assertEqual(await fetch_player_avatar_grid(api, [42, 42], 'http://localhost:25345'), result)
        self.assertEqual(api.get.call_args.kwargs['params']['userIds'], '42')
        self.assertEqual(api.get.call_args.kwargs['proxy'], 'http://localhost:25345')
        self.assertEqual(download.call_args.args, ({0: 'https://tr.rbxcdn.com/friend.png'}, 1, 'http://localhost:25345'))


class AvatarCommandTest(unittest.IsolatedAsyncioTestCase):
    async def run_command(self, avatar_result=None, error=None, *, missing_server=False, fallback=None):
        cog = RobloxCog(SimpleNamespace(db=SimpleNamespace(list_roblox_watches=AsyncMock(return_value=[]))))
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._presences = AsyncMock(side_effect=[{1: PRESENCE}, {1: PRESENCE}])
        cog._account_online_friend_ids = AsyncMock(return_value=[])
        cog.server_info.find_server = AsyncMock(return_value=({'id': A, 'playing': 20, 'maxPlayers': 30, 'playerTokens': ['token']}, 'Public', None))
        if missing_server:
            cog.server_info.find_server.return_value = (None, 'Unverified', 'Search limit reached')
        cog.session = SimpleNamespace()
        interaction = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()), guild_id=1, user=SimpleNamespace(id=1))
        with patch('cogs.roblox.fetch_server_avatar_grid', new=AsyncMock(return_value=avatar_result, side_effect=error)), patch('utils.roblox_avatars.fetch_player_avatar_grid', new=AsyncMock(return_value=fallback or (None, 0, 1))):
            await RobloxCog.rbx_server.callback(cog, interaction, '1')
        return interaction.followup.send.call_args.kwargs

    async def test_grid_is_uploaded_and_attached_to_embed(self):
        reply = await self.run_command((BytesIO(png('red')), 1, 1))
        self.assertEqual(reply['file'].filename, 'server-avatars.png')
        self.assertEqual(reply['embed'].image.url, 'attachment://server-avatars.png')
        fields = {field.name: field.value for field in reply['embed'].fields}
        self.assertIn('5 per row', fields['Server avatar previews'])
        self.assertIn('20 players in server', fields['Server avatar previews'])
        self.assertEqual(reply['view'].pages[0].image.url, 'attachment://server-avatars.png')

    async def test_search_limit_does_not_substitute_typed_player_avatar(self):
        reply = await self.run_command(missing_server=True, fallback=(BytesIO(png('blue')), 1, 1))
        self.assertNotIn('file', reply)
        self.assertTrue(any('exact server was not found' in field.value for field in reply['embed'].fields))

    async def test_unusable_tokens_do_not_substitute_profile_avatars(self):
        reply = await self.run_command((None, 0, 5), fallback=(BytesIO(png('green')), 1, 1))
        self.assertNotIn('file', reply)
        self.assertTrue(any('did not return usable player previews' in field.value for field in reply['embed'].fields))

    async def test_thumbnail_failure_keeps_server_report(self):
        reply = await self.run_command(error=TimeoutError())
        self.assertNotIn('file', reply)
        self.assertEqual(reply['embed'].title, 'Roblox • Server information')
        self.assertTrue(any(field.name == 'Server avatars' for field in reply['embed'].fields))


if __name__ == '__main__':
    unittest.main()
