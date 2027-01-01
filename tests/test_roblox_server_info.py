import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from cogs.roblox import RobloxCog
from utils.roblox_server import RobloxServerInfo, RobloxServerReportView

A = '12345678-1234-4234-8234-123456789abc'
B = '87654321-4321-4321-8321-cba987654321'
PRESENCE = {'userPresenceType': 2, 'placeId': 123, 'gameId': A, 'lastLocation': 'Example'}
PROFILE = {'id': 1, 'name': 'ExampleUser', 'displayName': 'Example Display'}


class ServerInfoTest(unittest.IsolatedAsyncioTestCase):
    async def test_paginated_match_includes_full_servers(self):
        info = RobloxServerInfo()
        server = {'id': A, 'playing': 10, 'maxPlayers': 10}
        get = AsyncMock(side_effect=[{'data': [], 'nextPageCursor': 'page-two'}, {'data': [server]}])
        result = await info.find_server(get, 123, A)
        self.assertEqual(result, (server, 'Public', None))
        self.assertEqual(get.call_args.kwargs['params']['sortOrder'], 'Desc')
        self.assertEqual(get.call_args.kwargs['params']['excludeFullGames'], 'false')

    async def test_exact_friend_server_is_found_without_public_scan(self):
        server = {'id': A, 'playing': 22, 'maxPlayers': 30, 'playerTokens': ['token']}
        get = AsyncMock(return_value={'data': [server], 'nextPageCursor': None})
        row, kind, note = await RobloxServerInfo().find_server(get, 123, A, friends_first=True)
        self.assertIs(row, server)
        self.assertEqual(get.await_count, 1)
        self.assertTrue(get.call_args.args[0].endswith('/servers/Friend'))
        self.assertEqual(kind, 'Unverified')
        self.assertIn('friend-server', note)

    async def test_unrelated_friend_server_is_not_substituted(self):
        target = {'id': A, 'playing': 5}
        get = AsyncMock(side_effect=[{'data': [{'id': B}]}, {'data': [target]}])
        row, kind, _ = await RobloxServerInfo().find_server(get, 123, A, friends_first=True)
        self.assertIs(row, target)
        self.assertEqual(kind, 'Public')
        self.assertTrue(get.call_args.args[0].endswith('/servers/Public'))

    async def test_friend_list_failure_uses_public_lookup(self):
        get = AsyncMock(side_effect=[TimeoutError(), {'data': [{'id': A}]}])
        row, kind, _ = await RobloxServerInfo().find_server(get, 123, A, friends_first=True)
        self.assertEqual(row['id'], A)
        self.assertEqual(kind, 'Public')

    async def test_absent_server_is_never_assumed_private(self):
        result = await RobloxServerInfo().find_server(AsyncMock(return_value={'data': []}), 123, A)
        self.assertEqual(result[1], 'Unverified')
        self.assertIn('does not prove it is private', result[2])

    async def test_search_cap_and_api_failure_return_unverified(self):
        get = AsyncMock(return_value={'data': [], 'nextPageCursor': 'another'})
        result = await RobloxServerInfo().find_server(get, 123, A, max_pages=1)
        self.assertEqual(get.await_count, 1)
        self.assertIn('limit', result[2])
        result = await RobloxServerInfo().find_server(AsyncMock(side_effect=TimeoutError()), 123, A)
        self.assertEqual(result[1], 'Unverified')

    def test_observed_time_resets_on_hop_gap_and_offline(self):
        info = RobloxServerInfo()
        now = datetime.now(timezone.utc)
        info.observe({1: PRESENCE}, now)
        info.observe({1: PRESENCE}, now + timedelta(seconds=10))
        self.assertEqual(info.observations[1]['since'], now)
        info.observe({1: PRESENCE | {'gameId': B}}, now + timedelta(seconds=20))
        self.assertEqual(info.observations[1]['since'], now + timedelta(seconds=20))
        info.observe({1: PRESENCE | {'gameId': B}}, now + timedelta(seconds=70))
        self.assertEqual(info.observations[1]['since'], now + timedelta(seconds=70))
        info.observe({1: {'userPresenceType': 0}}, now + timedelta(seconds=71))
        self.assertNotIn(1, info.observations)

    def test_same_experience_is_not_same_server(self):
        key = RobloxServerInfo.server_key(PRESENCE)
        self.assertNotEqual(key, RobloxServerInfo.server_key(PRESENCE | {'gameId': B}))
        self.assertIsNone(RobloxServerInfo.server_key(PRESENCE | {'gameId': None}))
        self.assertIsNone(RobloxServerInfo.server_key(PRESENCE | {'placeId': None}))

    def test_embed_limits_and_honest_partial_roster(self):
        info = RobloxServerInfo()
        players = {uid: {'id': uid, 'name': 'n' * 40, 'displayName': '@everyone ' + '*' * 100} for uid in range(1, 101)}
        embed = info.build_embed(PROFILE, PRESENCE, {'playing': 100, 'maxPlayers': 100, 'fps': 59.9, 'ping': 50}, 'Public', players)
        self.assertLessEqual(len(embed), 6000)
        self.assertLessEqual(len(embed.fields), 25)
        self.assertTrue(all(len(field.value) <= 1024 for field in embed.fields))
        self.assertTrue(any('partial roster' in field.name for field in embed.fields))
        self.assertNotIn('Data availability', [field.name for field in embed.fields])
        self.assertIn('actual join times', embed.footer.text)
        self.assertNotIn('@everyone', str(embed.to_dict()))
        hidden = info.build_embed(PROFILE, {'userPresenceType': 2}, None, 'Unverified', {})
        self.assertTrue(any('Server details unavailable' == field.name for field in hidden.fields))
        self.assertFalse(any('Players / capacity' == field.name for field in hidden.fields))


class RosterPaginationTest(unittest.IsolatedAsyncioTestCase):
    async def test_every_confirmed_profile_is_available_across_pages(self):
        info = RobloxServerInfo()
        players = {uid: {'id': uid, 'name': f'User{uid:03}', 'displayName': f'Display {uid}'} for uid in range(1, 122)}
        pages = info.build_pages(PROFILE, PRESENCE, {'playing': 121, 'maxPlayers': 150}, 'Public', players)
        self.assertEqual(len(pages), 5)
        for uid in players:
            self.assertTrue(any(f'(@User{uid:03})' in str(page.to_dict()) for page in pages))
        for page in pages:
            self.assertLessEqual(len(page), 6000)
            self.assertTrue(all(len(field.value) <= 1024 for field in page.fields))
            self.assertNotIn('Data availability', [field.name for field in page.fields])
            self.assertIn('Partial roster', page.footer.text)
        view = RobloxServerReportView(pages, info.join_url(PRESENCE))
        self.assertTrue(view.previous_page.disabled)
        self.assertFalse(view.next_page.disabled)
        interaction = SimpleNamespace(response=SimpleNamespace(edit_message=AsyncMock()))
        await view.next_page.callback(interaction)
        self.assertEqual(view.page, 1)
        self.assertIs(interaction.response.edit_message.call_args.kwargs['embed'], pages[1])
        for _ in range(10):
            await view.next_page.callback(interaction)
        self.assertEqual(view.page, 4)
        self.assertTrue(view.next_page.disabled)
        self.assertTrue(any(getattr(button, 'url', None) == info.join_url(PRESENCE) for button in view.children))
        await view.previous_page.callback(interaction)
        self.assertEqual(view.page, 3)

    async def test_single_page_has_only_join_button(self):
        page = RobloxServerInfo().build_pages(PROFILE, PRESENCE, None, 'Unverified', {1: PROFILE})[0]
        view = RobloxServerReportView([page], RobloxServerInfo.join_url(PRESENCE))
        self.assertEqual(len(view.children), 1)
        self.assertEqual(view.children[0].label, 'Join server')


class ServerCommandTest(unittest.IsolatedAsyncioTestCase):
    def make_cog(self):
        db = SimpleNamespace(list_roblox_watches=AsyncMock(return_value=[]))
        cog = RobloxCog(SimpleNamespace(db=db))
        cog._account_online_friend_ids = AsyncMock(return_value=[])
        cog._report_avatars = AsyncMock(return_value=(None, 0, 0, 'Server avatars'))
        return cog

    def interaction(self):
        return SimpleNamespace(response=SimpleNamespace(defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()), guild_id=77,
                               user=SimpleNamespace(id=55))

    async def test_offline_user_is_acknowledged_before_lookup(self):
        cog, interaction = self.make_cog(), self.interaction()
        async def resolve(query):
            interaction.response.defer.assert_awaited_once_with(thinking=True)
            return (1, 'ExampleUser')
        cog._resolve_user = AsyncMock(side_effect=resolve)
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._presences = AsyncMock(return_value={1: {'userPresenceType': 0}})
        cog.server_info.find_server = AsyncMock()
        await RobloxCog.rbx_server.callback(cog, interaction, 'ExampleUser')
        cog.server_info.find_server.assert_not_awaited()
        response = interaction.followup.send.call_args.kwargs
        self.assertNotIn('view', response)
        self.assertIn('Offline', response['embed'].fields[0].value)

    async def test_confirmed_players_are_guild_scoped_and_profile_fetch_uses_proxy(self):
        import config
        cog, interaction = self.make_cog(), self.interaction()
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._presences = AsyncMock(side_effect=[{1: PRESENCE}, {2: PRESENCE, 3: PRESENCE | {'gameId': B}}, {1: PRESENCE}])
        cog.bot.db.list_roblox_watches.return_value = [{'roblox_id': 2}, {'roblox_id': 3}]
        cog.server_info.find_server = AsyncMock(return_value=({'id': A, 'playing': 5, 'maxPlayers': 10, 'players': []}, 'Public', None))
        response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value={'data': [{'id': 2, 'name': 'SameServer', 'displayName': 'Same'}]}))
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        cog.session = SimpleNamespace(post=MagicMock(return_value=context))
        await RobloxCog.rbx_server.callback(cog, interaction, '1')
        cog.bot.db.list_roblox_watches.assert_awaited_once_with(77)
        self.assertEqual(cog.session.post.call_args.kwargs['json']['userIds'], [2])
        self.assertEqual(cog.session.post.call_args.kwargs['proxy'], config.ROBLOX_PROXY)
        embed = interaction.followup.send.call_args.kwargs['embed']
        self.assertIn('SameServer', str(embed.to_dict()))
        self.assertIsNotNone(interaction.followup.send.call_args.kwargs['view'])

    async def test_user_hop_drops_old_server_population(self):
        cog, interaction = self.make_cog(), self.interaction()
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._presences = AsyncMock(side_effect=[{1: PRESENCE}, {1: PRESENCE | {'gameId': B}}])
        cog.server_info.find_server = AsyncMock(return_value=({'id': A, 'playing': 5, 'maxPlayers': 10}, 'Public', None))
        await RobloxCog.rbx_server.callback(cog, interaction, '1')
        embed = interaction.followup.send.call_args.kwargs['embed']
        fields = {field.name: field.value for field in embed.fields}
        self.assertEqual(fields['Server type'], 'Unverified')
        self.assertEqual(fields['Players / capacity'], 'Not available')
        self.assertIn(B, fields['Server instance'])
        self.assertIn('changed servers', embed.footer.text)

    async def test_roster_over_25_fetches_all_confirmed_profiles_in_batches(self):
        cog, interaction = self.make_cog(), self.interaction()
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._presences = AsyncMock(side_effect=[{1: PRESENCE}, {1: PRESENCE}])
        server = {'id': A, 'playing': 121, 'maxPlayers': 150, 'players': list(range(1, 122))}
        cog.server_info.find_server = AsyncMock(return_value=(server, 'Public', None))
        def profile_batch(url, *, json, proxy):
            data = {'data': [{'id': uid, 'name': f'User{uid:03}', 'displayName': f'Display {uid}'} for uid in json['userIds']]}
            response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value=data))
            context = MagicMock()
            context.__aenter__ = AsyncMock(return_value=response)
            context.__aexit__ = AsyncMock(return_value=False)
            return context
        cog.session = SimpleNamespace(post=MagicMock(side_effect=profile_batch))
        await RobloxCog.rbx_server.callback(cog, interaction, '1')
        self.assertEqual(cog.session.post.call_count, 2)
        fetched = [uid for call in cog.session.post.call_args_list for uid in call.kwargs['json']['userIds']]
        self.assertEqual(fetched, list(range(2, 122)))
        view = interaction.followup.send.call_args.kwargs['view']
        self.assertEqual(len(view.pages), 5)
        self.assertTrue(any('User121' in str(page.to_dict()) for page in view.pages))

    async def test_cookie_friends_in_same_server_are_included_without_watches(self):
        cog, interaction = self.make_cog(), self.interaction()
        cog._get_roblox_json = AsyncMock(return_value=PROFILE)
        cog._account_online_friend_ids = AsyncMock(return_value=[1, 10, 11, 12, 13])
        cog._presences = AsyncMock(side_effect=[
            {1: PRESENCE},
            {10: PRESENCE, 11: PRESENCE | {'gameId': B},
             12: PRESENCE | {'gameId': None}, 13: PRESENCE | {'placeId': 999}},
            {1: PRESENCE},
        ])
        cog.server_info.find_server = AsyncMock(return_value=({'id': A, 'playing': 8, 'maxPlayers': 15, 'players': []}, 'Public', None))
        response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value={
            'data': [{'id': 10, 'name': 'CookieFriend', 'displayName': 'My Friend'}],
        }))
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        cog.session = SimpleNamespace(post=MagicMock(return_value=context))
        await RobloxCog.rbx_server.callback(cog, interaction, '1')
        cog._account_online_friend_ids.assert_awaited_once()
        self.assertEqual(cog._presences.call_args_list[1].args[0], [10, 11, 12, 13])
        self.assertEqual(cog.session.post.call_args.kwargs['json']['userIds'], [10])
        embed = interaction.followup.send.call_args.kwargs['embed']
        self.assertIn('CookieFriend', str(embed.to_dict()))
        self.assertIn('My Friend', str(embed.to_dict()))
        self.assertEqual(cog.bot.db.list_roblox_watches.return_value, [])

    async def test_unknown_username_reports_error(self):
        cog, interaction = self.make_cog(), self.interaction()
        cog._resolve_user = AsyncMock(return_value=None)
        await RobloxCog.rbx_server.callback(cog, interaction, 'NotAUser')
        self.assertIn('not found', interaction.followup.send.call_args.args[0])


class AccountFriendsTest(unittest.IsolatedAsyncioTestCase):
    async def test_uses_cookie_account_id_and_validates_friend_ids(self):
        cog = RobloxCog(SimpleNamespace())
        cog._get_roblox_json = AsyncMock(side_effect=[
            {'id': 900},
            {'data': [{'id': 10}, {'id': 20}, {'id': 10}, {'id': None}, {'id': True}, {'id': -1}]},
        ])
        with patch('config.ROBLOX_COOKIE', 'test-cookie'):
            self.assertEqual(await cog._account_online_friend_ids(), [10, 20])
        self.assertEqual(cog._get_roblox_json.call_args_list[0].args[0], 'https://users.roblox.com/v1/users/authenticated')
        self.assertEqual(cog._get_roblox_json.call_args_list[1].args[0], 'https://friends.roblox.com/v1/users/900/friends/online')

    async def test_no_cookie_skips_friends_request(self):
        cog = RobloxCog(SimpleNamespace())
        cog._get_roblox_json = AsyncMock()
        with patch('config.ROBLOX_COOKIE', None):
            self.assertEqual(await cog._account_online_friend_ids(), [])
        cog._get_roblox_json.assert_not_awaited()

    async def test_friends_get_requests_use_configured_proxy(self):
        import config
        cog = RobloxCog(SimpleNamespace())
        contexts = []
        for data in ({'id': 900}, {'data': [{'id': 10}]}):
            response = SimpleNamespace(raise_for_status=MagicMock(), json=AsyncMock(return_value=data))
            context = MagicMock()
            context.__aenter__ = AsyncMock(return_value=response)
            context.__aexit__ = AsyncMock(return_value=False)
            contexts.append(context)
        cog.session = SimpleNamespace(get=MagicMock(side_effect=contexts))
        with patch('config.ROBLOX_COOKIE', 'test-cookie'):
            self.assertEqual(await cog._account_online_friend_ids(), [10])
        for call in cog.session.get.call_args_list:
            self.assertEqual(call.kwargs['proxy'], config.ROBLOX_PROXY)


if __name__ == '__main__':
    unittest.main()
