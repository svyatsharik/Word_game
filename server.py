import json
import asyncio
from asyncio import StreamReader, StreamWriter
import uuid
from typing import Dict, List, Optional
from gameRoom import GameRoom
from player import Player
import logging

HOST = "0.0.0.0"
PORT = 5000

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

logger = logging.getLogger('server')

rooms: Dict[str, GameRoom] = {}
rooms_lock = asyncio.Lock()


async def send_json(writer: StreamWriter, obj: Dict):
    data = (json.dumps(obj) + "\n").encode("utf-8")
    writer.write(data)
    await writer.drain()


async def receiving_json(reader: StreamReader) -> Optional[Dict]:
    buffer = b""
    while True:
        try:
            chunk = await reader.read(1024)
            if not chunk:
                return None
            buffer += chunk
            if b"\n" in buffer:
                line, _, buffer = buffer.partition(b"\n")
                try:
                    return json.loads(line.decode("utf-8"))
                except json.JSONDecodeError:
                    return None
        except (ConnectionResetError, BrokenPipeError):
            return None


async def list_rooms_info() -> List[Dict]:
    async with rooms_lock:
        result = []
        for r in rooms.values():
            result.append(
                {
                    "id": r.id,
                    "max_players": r.max_players,
                    "current_players": len(r.players),
                    "started": r.started,
                }
            )
        return result


def validate_word(word: str, last_word: Optional[str]) -> Optional[str]:
    word = word.strip().lower()
    if len(word) <= 2:
        return "Слово слишком короткое"
    if not word.isalpha():
        return "Слово должно содержать только буквы"
    if last_word is None:
        return None
    last_word = last_word.lower()
    required = last_word[-1]
    if word[0] != required:
        return f"Слово должно начинаться на букву '{required}'"
    return None


async def remove_player_from_room(player: Player, room: GameRoom) -> bool:
    winner: Optional[Player] = None
    should_delete_room = False
    async with room.lock:
        logger.info(f"Игрок {player.name} покидает комнату {room.id}")
        if player in room.players:
            room.players.remove(player)
            if room.players:
                room.current_player_idx %= len(room.players)
            else:
                room.current_player_idx = 0

        if not room.players:
            logger.info(f"Комната {room.id} теперь пуста и будет удалена")
            should_delete_room = True
        elif room.started and len(room.players) == 1:
            winner = room.players[0]
            room.started = False
            should_delete_room = True

    if winner is not None:
        try:
            await send_json(
                winner.writer,
                {
                    "type": "win",
                    "message": "Вы победили! Все остальные игроки вышли из игры.",
                },
            )
            logger.info(f"Игрок {winner.name} победил в комнате {room.id}")
        except (OSError, ConnectionResetError, BrokenPipeError) as e:
            logger.warning(f"Ошибка при отправке сообщения о победе игроку {winner.name}: {e}")
    
    return should_delete_room


async def run_game_for_player(player: Player, room: GameRoom, reader: StreamReader):
    while True:
        async with room.lock:
            if player not in room.players:
                return
            
            if room._can_start_private():
                if room._start_game_private():
                    logger.info(f"Игра началась в комнате {room.id} с игроками: {[p.name for p in room.players]}")
                    await room._broadcast_private(
                        {
                            "type": "game_started",
                            "room_id": room.id,
                            "message": "Игра началась!",
                        }
                    )
            if room.started:
                break

            if len(room.players) == 0:
                return
        await asyncio.sleep(0.2)

    while True:
        async with room.lock:
            if not room.started:
                break
            started = room.started
        if not started:
            break
        current = await room.current_player()
        if current is None:
            break

        if current is player:
            while True:
                async with room.lock:
                    last_word = room.last_word
                await send_json(
                    player.writer,
                    {
                        "type": "your_turn",
                        "last_word": last_word,
                        "message": "Ваш ход, введите слово",
                    },
                )
                msg = await receiving_json(reader)
                if not msg:
                    logger.warning(f"Игрок {player.name} отключился во время своего хода (комната {room.id})")
                    should_delete = await remove_player_from_room(player, room)
                    if should_delete:
                        async with rooms_lock:
                            rooms.pop(room.id, None)
                            logger.info(f"Комната {room.id} удалена")
                    return
                if msg.get("type") == "quit":
                    logger.info(f"Игрок {player.name} вышел из игры (комната {room.id})")
                    should_delete = await remove_player_from_room(player, room)
                    if should_delete:
                        async with rooms_lock:
                            rooms.pop(room.id, None)
                            logger.info(f"Комната {room.id} удалена")
                    await send_json(player.writer, {"type": "lobby", "message": "Вы вышли из игры. Возврат в лобби."})
                    return
                if msg.get("type") != "word":
                    await send_json(
                        player.writer,
                        {
                            "type": "error",
                            "message": "Ожидалось слово",
                        },
                    )
                    continue
                word = str(msg.get("word", "")).strip()
                async with room.lock:
                    last_word = room.last_word
                error = validate_word(word, last_word)
                async with room.lock:
                    if word.lower() in room.used_words:
                        error = "Слово уже было использовано"
                    if error:
                        logger.debug(f"Игрок {player.name} в комнате {room.id} ввел неверное слово '{word}': {error}")
                        await send_json(
                            player.writer,
                            {
                                "type": "word_rejected",
                                "error": error,
                            },
                        )
                        continue
                    room.last_word = word
                    room.used_words.add(word.lower())
                    logger.info(f"Игрок {player.name} в комнате {room.id} сказал слово: {word}")
                    await room._broadcast_private(
                        {
                            "type": "word_accepted",
                            "player": player.name,
                            "word": word,
                        }
                    )
                    if room.players:
                        room.current_player_idx = (room.current_player_idx + 1) % len(room.players)
                    break
        else:
            await asyncio.sleep(0.2)


async def handle_client(reader: StreamReader, writer: StreamWriter):
    player_name = None
    addr = writer.get_extra_info('peername')
    try:
        logger.info(f"Новое подключение от {addr}")
        await send_json(
            writer,
            {
                "type": "welcome",
                "message": "Добро пожаловать в игру в города!",
            },
        )

        msg = await receiving_json(reader)
        if not msg:
            logger.warning(f"Клиент {addr} отключился до ввода имени")
            return
        if msg.get("type") != "hello":
            logger.warning(f"Клиент {addr} отправил неверное сообщение при подключении: {msg.get('type')}")
            return
        player_name = str(msg.get("name") or f"player_{addr[1] if addr else 'unknown'}")
        logger.info(f"Игрок {player_name} присоединился к серверу (адрес: {addr})")

        player = Player(player_name, writer)

        while True:
            await send_json(
                writer,
                {
                    "type": "lobby",
                    "rooms": await list_rooms_info(),
                    "message": "Вы находитесь в лобби",
                },
            )
            msg = await receiving_json(reader)
            if not msg:
                if player_name:
                    logger.info(f"Игрок {player_name} отключился в лобби")
                else:
                    logger.info(f"Клиент {addr} отключился в лобби")
                return
            mtype = msg.get("type")
            game = None

            if mtype == "create_game":
                try:
                    max_players = int(msg.get("max_players", 2))
                except ValueError:
                    max_players = 2
                if max_players < 2 or max_players > 4:
                    max_players = 2
                room_id = str(uuid.uuid4())[:8]
                game = GameRoom(room_id, max_players)
                await game.add_player(player)
                async with rooms_lock:
                    rooms[room_id] = game
                logger.info(f"Игрок {player_name} создал комнату {room_id} (макс. игроков: {max_players})")
                await send_json(
                    writer,
                    {
                        "type": "room_joined",
                        "room_id": game.id,
                        "max_players": game.max_players,
                        "message": "Ожидание других игроков...",
                    },
                )

            elif mtype == "join_game":
                room_id = str(msg.get("room_id", ""))
                async with rooms_lock:
                    game = rooms.get(room_id)
                if game is None:
                    logger.warning(f"Игрок {player_name} попытался присоединиться к несуществующей комнате {room_id}")
                    continue
                if not await game.add_player(player):
                    logger.warning(f"Игрок {player_name} не смог присоединиться к комнате {room_id} (комната полна или игра началась)")
                    continue
                async with game.lock:
                    players_count = len(game.players)
                logger.info(f"Игрок {player_name} присоединился к комнате {room_id} ({players_count}/{game.max_players} игроков)")
                await send_json(
                    writer,
                    {
                        "type": "room_joined",
                        "room_id": game.id,
                        "max_players": game.max_players,
                        "message": "Вы присоединились к комнате. Ожидание старта игры...",
                    },
                )

            elif mtype == "quit":
                logger.info(f"Игрок {player_name} запросил выход из игры")
                await send_json(writer, {"type": "bye", "message": "Выход из игры"})
                return

            else:
                logger.warning(f"Игрок {player_name} отправил неизвестную команду: {mtype}")
                await send_json(
                    writer,
                    {
                        "type": "error",
                        "message": "Неизвестная команда",
                    },
                )
                continue

            if game is not None:
                await run_game_for_player(player, game, reader)
                game = None

    except (ConnectionResetError, BrokenPipeError) as e:
        if player_name:
            logger.warning(f"Игрок {player_name} отключился неожиданно: {type(e).__name__}")
        else:
            logger.warning(f"Клиент {addr} отключился неожиданно: {type(e).__name__}")
    except Exception as e:
        if player_name:
            logger.error(f"Ошибка при обработке игрока {player_name}: {type(e).__name__}: {e}", exc_info=True)
        else:
            logger.error(f"Ошибка при обработке клиента {addr}: {type(e).__name__}: {e}", exc_info=True)
    finally:
        if player_name:
            logger.info(f"Закрытие соединения с игроком {player_name}")
        else:
            logger.info(f"Закрытие соединения с клиентом {addr}")
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def main():
    logger.info(f"Запуск сервера на {HOST}:{PORT}")
    try:
        server = await asyncio.start_server(handle_client, HOST, PORT)
        logger.info("Сервер запущен и ожидает подключений...")
        async with server:
            await server.serve_forever()
    except OSError as e:
        logger.error(f"Ошибка при запуске сервера: {e}", exc_info=True)
        raise
    except KeyboardInterrupt:
        logger.info("Получен сигнал остановки сервера")
    except Exception as e:
        logger.error(f"Критическая ошибка сервера: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    asyncio.run(main())
