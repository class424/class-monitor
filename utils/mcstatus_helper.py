"""
Queries a Minecraft server for its live status using both the Java and
Bedrock protocols, and normalizes the result into a single PingResult that
keeps Java and Bedrock data separate (since a server can run either, both,
on the same IP, or on two different IPs).

Design:
  - Java is always probed on `java_host:25565` (fixed default Java port —
    this bot doesn't take a Java port, only a Bedrock one).
  - Bedrock is always probed on `bedrock_host:bedrock_port`, where
    `bedrock_host` defaults to the same IP as Java unless a second IP was
    given, and `bedrock_port` defaults to 19132 unless a port was given.
  - Both protocols are checked every time, regardless of whether a port
    was supplied, so servers running only one protocol are still detected
    automatically. Supplying a port simply means "Bedrock lives on a
    non-default port."
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from mcstatus import JavaServer, BedrockServer

from config import DEFAULT_JAVA_PORT, DEFAULT_BEDROCK_PORT

TIMEOUT = 5


def _split_host_port(host: str, default_port: int) -> tuple[str, int]:
    """Accept 'host' or 'host:port' (a single colon, so IPv6 is left alone)."""
    host = host.strip()
    if host.count(":") == 1:
        h, p = host.rsplit(":", 1)
        if p.isdigit():
            return h, int(p)
    return host, default_port


@dataclass
class PingResult:
    online: bool = False

    java_supported: bool = False
    java_ip: str | None = None
    java_players_online: int = 0
    java_players_max: int = 0
    java_player_names: list[str] = field(default_factory=list)
    java_motd: str | None = None
    java_version: str | None = None
    mods: list[str] = field(default_factory=list)

    bedrock_supported: bool = False
    bedrock_ip: str | None = None
    bedrock_players_online: int = 0
    bedrock_players_max: int = 0
    bedrock_motd: str | None = None
    bedrock_version: str | None = None

    @property
    def total_players_online(self) -> int:
        return self.java_players_online + self.bedrock_players_online

    @property
    def total_players_max(self) -> int:
        return self.java_players_max + self.bedrock_players_max


def _extract_mods(status) -> list[str]:
    """Forge/NeoForge mod names, if the server exposes them.

    mcstatus parses this into `status.forge_data.mods` (objects with a
    `.name`), not dicts; fall back to the raw JSON for older formats."""
    mods: list[str] = []
    try:
        forge_data = getattr(status, "forge_data", None)
        if forge_data is not None and getattr(forge_data, "mods", None):
            mods = [m.name for m in forge_data.mods]
    except Exception:
        mods = []
    if not mods:
        try:
            raw = status.raw or {}
            for m in (raw.get("forgeData") or {}).get("mods") or []:
                mods.append(m.get("modId") or m.get("modid") or "unknown")
            for m in (raw.get("modinfo") or {}).get("modList") or []:
                mods.append(m.get("modid") or "unknown")
        except Exception:
            mods = []
    seen: set[str] = set()
    return [m for m in mods if not (m in seen or seen.add(m))]


async def _ping_java(host: str, port: int) -> dict | None:
    try:
        host, port = _split_host_port(host, port)
        server = JavaServer.lookup(f"{host}:{port}", timeout=TIMEOUT)
        status = await asyncio.wait_for(server.async_status(), timeout=TIMEOUT)
        mods = _extract_mods(status)
        return {
            "players_online": status.players.online,
            "players_max": status.players.max,
            "player_names": [p.name for p in (status.players.sample or [])],
            "motd": status.motd.to_plain() if hasattr(status.motd, "to_plain") else str(status.description),
            "version": status.version.name,
            "mods": mods,
            "ip": f"{host}:{port}",
        }
    except Exception:
        return None


async def _ping_bedrock(host: str, port: int) -> dict | None:
    try:
        host, port = _split_host_port(host, port)
        server = BedrockServer.lookup(f"{host}:{port}", timeout=TIMEOUT)
        status = await asyncio.wait_for(server.async_status(), timeout=TIMEOUT)
        return {
            "players_online": status.players_online,
            "players_max": status.players_max,
            "motd": status.motd.to_plain() if hasattr(status.motd, "to_plain") else str(status.motd),
            "version": status.version.name,
            "ip": f"{host}:{port}",
        }
    except Exception:
        return None


async def ping_server(java_host: str, bedrock_host: str, bedrock_port: int | None = None) -> PingResult:
    java_port = DEFAULT_JAVA_PORT
    bport = bedrock_port or DEFAULT_BEDROCK_PORT

    java_result, bedrock_result = await asyncio.gather(
        _ping_java(java_host, java_port),
        _ping_bedrock(bedrock_host, bport),
    )

    result = PingResult()

    if java_result:
        result.online = True
        result.java_supported = True
        result.java_ip = java_result["ip"]
        result.java_players_online = java_result["players_online"]
        result.java_players_max = java_result["players_max"]
        result.java_player_names = java_result["player_names"]
        result.java_motd = java_result["motd"]
        result.java_version = java_result["version"]
        result.mods = java_result["mods"]

    if bedrock_result:
        result.online = True
        result.bedrock_supported = True
        result.bedrock_ip = bedrock_result["ip"]
        result.bedrock_players_online = bedrock_result["players_online"]
        result.bedrock_players_max = bedrock_result["players_max"]
        result.bedrock_motd = bedrock_result["motd"]
        result.bedrock_version = bedrock_result["version"]

    return result
