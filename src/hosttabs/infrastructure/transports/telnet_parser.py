from __future__ import annotations

import re
import struct

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
ECHO, SGA, TTYPE, NAWS = 1, 3, 24, 31


def _subnegotiation(option: int, payload: bytes) -> bytes:
    return bytes((IAC, SB, option)) + payload.replace(b"\xff", b"\xff\xff") + bytes((IAC, SE))


class TelnetParser:
    def __init__(self, terminal_type: str = "xterm") -> None:
        self._terminal_type = terminal_type.encode("ascii")
        self._size = (80, 24)
        self._local: dict[int, bool] = {}
        self._remote: dict[int, bool] = {}
        self._command: int | None = None
        self._iac = False
        self._sub: bytearray | None = None
        self._after_cr = False

    @property
    def naws_enabled(self) -> bool:
        return self._local.get(NAWS, False)

    def set_size(self, cols: int, rows: int) -> None:
        self._size = (cols, rows)

    def naws(self, cols: int, rows: int) -> bytes:
        return _subnegotiation(NAWS, struct.pack("!HH", cols, rows))

    def escape(self, data: bytes) -> bytes:
        return re.sub(rb"\r(?!\n)", b"\r\x00", data.replace(b"\xff", b"\xff\xff"))

    def _negotiate(self, command: int, option: int) -> bytes:
        if command in (DO, DONT):
            options = self._local
            allowed = {TTYPE, NAWS, SGA}
            accept, reject = WILL, WONT
        else:
            options = self._remote
            allowed = {ECHO, SGA}
            accept, reject = DO, DONT

        if command in (DONT, WONT):
            if not options.pop(option, False):
                return b""
            return bytes((IAC, reject, option))

        # Remember refusals too, until the peer withdraws its request.
        if option in options:
            return b""
        enabled = option in allowed
        options[option] = enabled
        reply = bytes((IAC, accept if enabled else reject, option))
        if command == DO and option == NAWS:
            reply += self.naws(*self._size)
        return reply

    def feed(self, data: bytes) -> tuple[bytes, bytes]:
        output = bytearray()
        replies = bytearray()
        for value in data:
            if self._command is not None:
                replies.extend(self._negotiate(self._command, value))
                self._command = None
                continue

            if self._iac:
                self._iac = False
                if value != IAC:
                    if self._sub is not None:
                        if value == SE:
                            if self._sub == bytes((TTYPE, 1)):
                                replies.extend(_subnegotiation(TTYPE, b"\0" + self._terminal_type))
                            self._sub = None
                    elif value == SB:
                        self._sub = bytearray()
                    elif value in (DO, DONT, WILL, WONT):
                        self._command = value
                    continue
            elif value == IAC:
                self._iac = True
                continue

            if self._sub is not None:
                if len(self._sub) < 64:
                    self._sub.append(value)
            else:
                if not (self._after_cr and value == 0):
                    output.append(value)
                self._after_cr = value == 13
        return bytes(output), bytes(replies)
