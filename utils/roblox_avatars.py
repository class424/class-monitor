"""Compact server avatar previews from Roblox's disclosed thumbnail tokens."""
from __future__ import annotations

import asyncio
from io import BytesIO
from urllib.parse import urlsplit

import aiohttp
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

COLUMNS = 5
TILE = 64
GAP = 6
PADDING = 8
MAX_IMAGE_BYTES = 2 * 1024 * 1024


def render_avatar_grid(images):
    """Lay out thumbnails in five fixed columns, with placeholders on errors."""
    if not images:
        return None, 0
    width = COLUMNS * TILE + (COLUMNS - 1) * GAP + 2 * PADDING
    rows = (len(images) + COLUMNS - 1) // COLUMNS
    height = rows * TILE + (rows - 1) * GAP + 2 * PADDING
    canvas = Image.new('RGB', (width, height), (43, 45, 49))
    draw = ImageDraw.Draw(canvas)
    rendered = 0
    for index, data in enumerate(images):
        x = PADDING + (index % COLUMNS) * (TILE + GAP)
        y = PADDING + (index // COLUMNS) * (TILE + GAP)
        draw.rounded_rectangle((x, y, x + TILE - 1, y + TILE - 1), radius=7, fill=(57, 60, 65))
        pasted = False
        if data:
            try:
                with Image.open(BytesIO(data)) as source:
                    if source.width <= 512 and source.height <= 512:
                        tile = ImageOps.contain(source.convert('RGBA'), (TILE, TILE))
                        canvas.paste(tile, (x + (TILE - tile.width) // 2, y + (TILE - tile.height) // 2), tile)
                        pasted = True
                        rendered += 1
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                pass
        if not pasted:
            draw.text((x + 29, y + 25), '?', fill=(180, 184, 190))
    if not rendered:
        return None, 0
    output = BytesIO()
    canvas.save(output, format='PNG', optimize=True)
    output.seek(0)
    return output, rendered


async def fetch_server_avatar_grid(api_session, server, proxy):
    tokens = list(dict.fromkeys(token for token in (server or {}).get('playerTokens', [])
                              if isinstance(token, str) and token))
    if not tokens:
        return None, 0, 0
    # Bound work on malformed responses; Roblox normally discloses five tokens.
    tokens = tokens[:1000]
    urls = {}
    try:
        async with asyncio.timeout(10):
            for offset in range(0, len(tokens), 100):
                payload = [{'requestId': f'avatar-{index}', 'type': 'AvatarHeadShot',
                            'targetId': 0, 'token': token, 'format': 'Png',
                            'size': '150x150', 'isCircular': False}
                           for index, token in enumerate(tokens[offset:offset + 100], start=offset)]
                async with api_session.post('https://thumbnails.roblox.com/v1/batch',
                                            json=payload, proxy=proxy) as response:
                    response.raise_for_status()
                    data = await response.json()
                for item in data.get('data', []):
                    request_id = item.get('requestId', '')
                    if not request_id.startswith('avatar-'):
                        continue
                    try:
                        index = int(request_id.removeprefix('avatar-'))
                    except ValueError:
                        continue
                    url = item.get('imageUrl')
                    if not url or item.get('state') != 'Completed' or not 0 <= index < len(tokens):
                        continue
                    parsed = urlsplit(url)
                    host = parsed.hostname or ''
                    if parsed.scheme == 'https' and host.endswith('.rbxcdn.com') and not parsed.username and not parsed.password:
                        urls[index] = url
    except (aiohttp.ClientError, TimeoutError):
        pass
    return await _download_avatar_urls(urls, len(tokens), proxy)


async def fetch_player_avatar_grid(api_session, user_ids, proxy):
    """Fallback only for identities already confirmed in the exact server."""
    ids = list(dict.fromkeys(uid for uid in user_ids if isinstance(uid, int)
                            and not isinstance(uid, bool) and uid > 0))[:1000]
    if not ids:
        return None, 0, 0
    positions = {uid: index for index, uid in enumerate(ids)}
    urls = {}
    try:
        async with asyncio.timeout(10):
            for offset in range(0, len(ids), 100):
                async with api_session.get(
                    'https://thumbnails.roblox.com/v1/users/avatar-headshot',
                    params={'userIds': ','.join(map(str, ids[offset:offset + 100])),
                            'size': '150x150', 'format': 'Png', 'isCircular': 'false'},
                    proxy=proxy,
                ) as response:
                    response.raise_for_status()
                    data = await response.json()
                for item in data.get('data', []):
                    uid = item.get('targetId')
                    url = item.get('imageUrl')
                    if uid not in positions or item.get('state') != 'Completed' or not url:
                        continue
                    parsed = urlsplit(url)
                    if (parsed.scheme == 'https' and (parsed.hostname or '').endswith('.rbxcdn.com')
                            and not parsed.username and not parsed.password):
                        urls[positions[uid]] = url
    except (aiohttp.ClientError, TimeoutError):
        pass
    return await _download_avatar_urls(urls, len(ids), proxy)


async def _download_avatar_urls(urls, total, proxy):
    images = [None] * total
    if not urls:
        return None, 0, total
    sem = asyncio.Semaphore(4)
    # This session intentionally has no Roblox Cookie header, including redirects.
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as downloads:
        async def download(index, url):
            async with sem:
                try:
                    async with downloads.get(url, proxy=proxy, allow_redirects=False) as response:
                        response.raise_for_status()
                        if not 200 <= response.status < 300:
                            return
                        content = bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            content.extend(chunk)
                            if len(content) > MAX_IMAGE_BYTES:
                                return
                        images[index] = bytes(content)
                except (aiohttp.ClientError, TimeoutError):
                    pass
        try:
            async with asyncio.timeout(10):
                await asyncio.gather(*(download(index, url) for index, url in urls.items()))
        except TimeoutError:
            pass
    output, rendered = await asyncio.to_thread(render_avatar_grid, images)
    return output, rendered, total
