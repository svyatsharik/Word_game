import json
import os
import socket
from typing import Dict, Optional

# HOST = os.getenv("SERVER_HOST", "127.0.0.1")
# PORT = int(os.getenv("SERVER_PORT", "5000"))
HOST = os.getenv("SERVER_HOST", "metro.proxy.rlwy.net")
PORT = int(os.getenv("SERVER_PORT", "13367"))

def send_json(s: socket.socket, obj: Dict) -> None:
    data = (json.dumps(obj) + "\n").encode("utf-8")
    s.sendall(data)


def receiving_json(s: socket.socket) -> Optional[Dict]:
    buffer = b""
    while True:
        chunk = s.recv(1024)
        if not chunk:
            return None
        buffer += chunk
        if b"\n" in buffer:
            line, _, _ = buffer.partition(b"\n")
            try:
                return json.loads(line.decode("utf-8"))
            except json.JSONDecodeError:
                return None


def home_page(conn: socket.socket):
    while True:
        msg = receiving_json(conn)
        if not msg:
            print("Соединение с сервером потеряно.")
            return
        mtype = msg.get("type")

        if mtype == "welcome":
            print(msg.get("message", ""))
            name = input("Введите ваше имя: ").strip() or "Player"
            send_json(conn, {"type": "hello", "name": name})

        elif mtype == "lobby":
            print("\n=== Лобби ===")
            print(msg.get("message", ""))
            rooms = msg.get("rooms", [])
            if rooms:
                print("Список комнат:")
                for r in rooms:
                    print(
                        f"  {r['id']}: {r['current_players']}/{r['max_players']} "
                        f"{'(идет игра)' if r['started'] else '(ожидание)'}"
                    )
            else:
                print("Пока нет комнат.")

            print("\nВыберите действие:")
            print("  1 - Создать игру")
            print("  2 - Присоединиться к игре")
            print("  3 - Выйти")
            choice = input("> ").strip()
            while choice not in ["1", "2", "3"]:
                print("Неизвестный выбор.")
                choice = input("> ").strip()

            if choice == "1":
                max_players = input("Введите количество игроков (2-4): ").strip()
                while max_players not in ["2", "3", "4"]:
                    print("Неизвестный выбор.")
                    max_players = input("Введите количество игроков (2-4): ").strip()
                send_json(conn, {"type": "create_game", "max_players": int(max_players)})
            elif choice == "2":
                room_id = input("Введите ID комнаты: ").strip()
                send_json(conn, {"type": "join_game", "room_id": room_id})
            elif choice == "3":
                send_json(conn, {"type": "quit"})
                return

        elif mtype == "room_joined":
            print("\nВы в комнате", msg.get("room_id"))
            print(msg.get("message", ""))
            game_page(conn)

        elif mtype == "error":
            print("Ошибка:", msg.get("message", ""))

        elif mtype == "bye":
            print(msg.get("message", ""))
            return

        else:
            if "message" in msg:
                print(msg["message"])


def game_page(conn: socket.socket):
    print("Ожидание начала игры...")
    while True:
        msg = receiving_json(conn)
        if not msg:
            print("Соединение с сервером потеряно.")
            return
        mtype = msg.get("type")

        if mtype == "game_started":
            print("\n=== Игра началась! ===")

        elif mtype == "your_turn":
            print("\nВаш ход.")
            last_word = msg.get("last_word")
            if last_word:
                print(f"Предыдущее слово: {last_word}")
            word = input("Введите новое слово (или 'quit' для выхода): ").strip()
            if word.lower() == "quit":
                send_json(conn, {"type": "quit"})
                return
            send_json(conn, {"type": "word", "word": word})

        elif mtype == "word_accepted":
            print(f"{msg.get('player')} сказал слово: {msg.get('word')}")

        elif mtype == "word_rejected":
            print("Слово отклонено:", msg.get("error", ""))
            last_word = msg.get("last_word")
            if last_word:
                print(f"Предыдущее слово: {last_word}")
            word = input("Введите новое слово (или 'quit' для выхода): ").strip()
            if word.lower() == "quit":
                send_json(conn, {"type": "quit"})
                return
            send_json(conn, {"type": "word", "word": word})

        elif mtype == "win":
            print("\n=== Победа! ===")
            print(msg.get("message", "Вы победили!"))
            return

        elif mtype == "error":
            print("Ошибка:", msg.get("message", ""))

        elif mtype == "bye":
            print(msg.get("message", ""))
            return

        elif mtype == "lobby":
            print("\nВозврат в лобби.")
            return

        else:
            if "message" in msg:
                print(msg["message"])


def main():
    print(f"Подключение к серверу {HOST}:{PORT} ...")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(10)
            s.connect((HOST, PORT))
            s.settimeout(None)
            home_page(s)
    except ConnectionRefusedError:
        print(f"Ошибка: Не удалось подключиться к серверу {HOST}:{PORT}")
    except socket.timeout:
        print(f"Ошибка: Превышено время ожидания подключения к серверу {HOST}:{PORT}")
    except socket.gaierror as e:
        print(f"Ошибка: Не удалось найти сервер {HOST}. Детали: {e}")
    except OSError as e:
        print(f"Ошибка подключения к серверу {HOST}:{PORT}. Детали: {e}")
    except Exception as e:
        print(f"Неожиданная ошибка при подключении к серверу: {e}")


if __name__ == "__main__":
    main()
