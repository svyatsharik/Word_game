from typing import Dict, List, Optional
import asyncio
import json
from player import Player


class GameRoom:
    def __init__(self, room_id: str, max_players: int):
        self.id = room_id
        self.max_players = max_players
        self.players: List[Player] = []
        self.lock = asyncio.Lock()
        self.started = False
        self.current_player_idx = 0
        self.last_word: Optional[str] = None
        self.used_words = set()

    async def _broadcast_private(self, message: Dict):
        data = (json.dumps(message) + "\n").encode("utf-8")
        for p in self.players:
            try:
                p.writer.write(data)
                await p.writer.drain()
            except (OSError, ConnectionResetError, BrokenPipeError):
                pass

    async def broadcast(self, message: Dict):
        async with self.lock:
            await self._broadcast_private(message)

    async def add_player(self, player: Player) -> bool:
        async with self.lock:
            if len(self.players) >= self.max_players or self.started:
                return False
            self.players.append(player)
            return True

    def _can_start_private(self) -> bool:
        return len(self.players) == self.max_players and not self.started

    async def can_start(self) -> bool:
        async with self.lock:
            return self._can_start_private()

    def _start_game_private(self) -> bool:
        if self.started:
            return False
        if len(self.players) != self.max_players:
            return False
        self.started = True
        self.current_player_idx = 0
        self.last_word = None
        self.used_words = set()
        return True

    async def start_game(self) -> bool:
        async with self.lock:
            return self._start_game_private()

    async def current_player(self) -> Optional[Player]:
        async with self.lock:
            if not self.players:
                return None
            return self.players[self.current_player_idx]

    async def next_turn(self):
        async with self.lock:
            if not self.players:
                return
            self.current_player_idx = (self.current_player_idx + 1) % len(self.players)
