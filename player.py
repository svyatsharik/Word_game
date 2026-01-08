from asyncio import StreamWriter


class Player:
    def __init__(self, name: str, writer: StreamWriter):
        self.name = name
        self.writer = writer
