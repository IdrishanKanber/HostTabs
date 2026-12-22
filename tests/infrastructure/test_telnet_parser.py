from __future__ import annotations

import pytest

from termdeck.infrastructure.transports.telnet_parser import (
    DO,
    DONT,
    ECHO,
    IAC,
    NAWS,
    SB,
    SE,
    SGA,
    TTYPE,
    WILL,
    WONT,
    TelnetParser,
)

BINARY = 0
LINEMODE = 34
NOP = 241
GO_AHEAD = 249


def cmd(*values: int) -> bytes:
    return bytes((IAC, *values))


def test_constants() -> None:
    assert (IAC, DONT, DO, WONT, WILL, SB, SE) == (255, 254, 253, 252, 251, 250, 240)
    assert (ECHO, SGA, TTYPE, NAWS) == (1, 3, 24, 31)


@pytest.mark.parametrize("data", [b"", b"hello\r\nSW1>", "ğüşİ".encode()])
def test_plain_data_passthrough(data: bytes) -> None:
    assert TelnetParser().feed(data) == (data, b"")


@pytest.mark.parametrize(
    ("request_", "reply"),
    [
        (cmd(DO, TTYPE), cmd(WILL, TTYPE)),
        (cmd(DO, SGA), cmd(WILL, SGA)),
        (cmd(WILL, ECHO), cmd(DO, ECHO)),
        (cmd(WILL, SGA), cmd(DO, SGA)),
        (cmd(DO, ECHO), cmd(WONT, ECHO)),
        (cmd(DO, BINARY), cmd(WONT, BINARY)),
        (cmd(DO, LINEMODE), cmd(WONT, LINEMODE)),
        (cmd(WILL, BINARY), cmd(DONT, BINARY)),
        (cmd(WILL, NAWS), cmd(DONT, NAWS)),
        (cmd(DO, IAC), cmd(WONT, IAC)),
    ],
)
def test_policy_reply_and_no_loop(request_: bytes, reply: bytes) -> None:
    parser = TelnetParser()
    assert parser.feed(request_) == (b"", reply)
    assert parser.feed(request_) == (b"", b"")


def test_do_and_will_are_tracked_separately() -> None:
    parser = TelnetParser()
    assert parser.feed(cmd(WILL, SGA) + cmd(DO, SGA)) == (b"", cmd(DO, SGA) + cmd(WILL, SGA))


def test_do_naws_reply_contains_current_size() -> None:
    parser = TelnetParser()
    assert not parser.naws_enabled
    parser.set_size(132, 43)
    assert parser.feed(cmd(DO, NAWS)) == (b"", cmd(WILL, NAWS) + parser.naws(132, 43))
    assert parser.naws_enabled
    assert parser.feed(cmd(DO, NAWS)) == (b"", b"")


def test_default_size_is_80x24() -> None:
    parser = TelnetParser()
    assert parser.feed(cmd(DO, NAWS)) == (b"", cmd(WILL, NAWS) + parser.naws(80, 24))


def test_dont_disables_and_can_be_enabled_again() -> None:
    parser = TelnetParser()
    parser.feed(cmd(DO, NAWS))
    assert parser.feed(cmd(DONT, NAWS)) == (b"", cmd(WONT, NAWS))
    assert not parser.naws_enabled
    assert parser.feed(cmd(DONT, NAWS)) == (b"", b"")
    assert parser.feed(cmd(DO, NAWS)) == (b"", cmd(WILL, NAWS) + parser.naws(80, 24))
    assert parser.naws_enabled


def test_wont_disables_and_can_be_enabled_again() -> None:
    parser = TelnetParser()
    parser.feed(cmd(WILL, ECHO))
    assert parser.feed(cmd(WONT, ECHO)) == (b"", cmd(DONT, ECHO))
    assert parser.feed(cmd(WONT, ECHO)) == (b"", b"")
    assert parser.feed(cmd(WILL, ECHO)) == (b"", cmd(DO, ECHO))


def test_dont_and_wont_for_unused_option_are_ignored() -> None:
    assert TelnetParser().feed(cmd(DONT, NAWS) + cmd(WONT, ECHO)) == (b"", b"")


def test_naws_encoding() -> None:
    parser = TelnetParser()
    assert parser.naws(80, 24) == cmd(SB, NAWS, 0, 80, 0, 24, IAC, SE)
    assert parser.naws(300, 24) == cmd(SB, NAWS, 1, 44, 0, 24, IAC, SE)


def test_naws_doubles_255() -> None:
    parser = TelnetParser()
    assert parser.naws(255, 24) == cmd(SB, NAWS, 0, 255, 255, 0, 24, IAC, SE)


def test_terminal_type() -> None:
    request = cmd(SB, TTYPE, 1, IAC, SE)
    for name in ("xterm", "vt100"):
        expected = cmd(SB, TTYPE, 0) + name.encode() + cmd(SE)
        assert TelnetParser(name).feed(request) == (b"", expected)
    assert TelnetParser().feed(request)[1] == cmd(SB, TTYPE, 0) + b"xterm" + cmd(SE)


def test_other_subnegotiation_is_dropped() -> None:
    data = b"a" + cmd(SB, LINEMODE, 1, 2, IAC, IAC, 3, IAC, SE) + b"b"
    assert TelnetParser().feed(data) == (b"ab", b"")


def test_very_long_subnegotiation_is_dropped() -> None:
    data = cmd(SB, LINEMODE) + b"x" * 100_000 + cmd(SE) + b"ok"
    assert TelnetParser().feed(data) == (b"ok", b"")


def test_other_commands_are_dropped() -> None:
    assert TelnetParser().feed(b"a" + cmd(NOP) + b"b" + cmd(GO_AHEAD) + b"c") == (b"abc", b"")


def test_escaped_iac_is_literal() -> None:
    assert TelnetParser().feed(b"a" + cmd(IAC) + b"b") == (b"a\xffb", b"")


def test_incoming_cr_nul() -> None:
    assert TelnetParser().feed(b"a\r\0b\r\nc\0d") == (b"a\rb\r\nc\0d", b"")


def test_trailing_cr_is_returned_immediately() -> None:
    parser = TelnetParser()
    assert parser.feed(b"a\r") == (b"a\r", b"")
    assert parser.feed(b"\0b") == (b"b", b"")


STREAM = (
    b"hi\r\0"
    + cmd(DO, NAWS)
    + b"x"
    + cmd(IAC)
    + cmd(WILL, ECHO)
    + cmd(SB, TTYPE, 1, IAC, SE)
    + cmd(NOP)
    + cmd(DO, LINEMODE)
    + b"\r\nend"
)
STREAM_DATA = b"hi\rx\xff\r\nend"


def _stream_replies() -> bytes:
    return (
        cmd(WILL, NAWS)
        + TelnetParser().naws(80, 24)
        + cmd(DO, ECHO)
        + cmd(SB, TTYPE, 0)
        + b"xterm"
        + cmd(SE)
        + cmd(WONT, LINEMODE)
    )


@pytest.mark.parametrize("cut", range(len(STREAM) + 1))
def test_split_at_every_position(cut: int) -> None:
    parser = TelnetParser()
    data1, replies1 = parser.feed(STREAM[:cut])
    data2, replies2 = parser.feed(STREAM[cut:])
    assert data1 + data2 == STREAM_DATA
    assert replies1 + replies2 == _stream_replies()


def test_one_byte_at_a_time() -> None:
    parser = TelnetParser()
    parts = [parser.feed(bytes([value])) for value in STREAM]
    assert b"".join(data for data, _ in parts) == STREAM_DATA
    assert b"".join(replies for _, replies in parts) == _stream_replies()


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        (b"", b""),
        (b"show ver\r", b"show ver\r\0"),
        (b"a\r\nb", b"a\r\nb"),
        (b"\r\r\n", b"\r\0\r\n"),
        (b"a\xffb", b"a\xff\xffb"),
        (b"\n", b"\n"),
    ],
)
def test_escape(raw: bytes, escaped: bytes) -> None:
    assert TelnetParser().escape(raw) == escaped
