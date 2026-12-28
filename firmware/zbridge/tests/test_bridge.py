"""A ponte sozinha, com um rádio de mentira que só guarda e devolve bytes."""

import asyncio
import binascii
import contextlib
import os
import re
import sys
from pathlib import Path

import pytest
from zbridge_process import BINARY, Bridge, free_port, running, until

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ferramentas"))
import pack  # noqa: E402


class Radio:
    def __init__(self):
        self.received = bytearray()
        self.writer = None

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        if self.writer:
            self.writer.close()
        self.server.close()

    async def _client(self, reader, writer):
        self.writer = writer
        while data := await reader.read(4096):
            self.received += data


@pytest.fixture
async def radio():
    async with Radio() as radio:
        yield radio


async def test_nothing_is_open_before_the_configuration(tmp_path, radio):
    bridge = Bridge(tmp_path, radio.port)
    await bridge.start()
    assert "not configured" in bridge.output
    for port in (6638, 9638):
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.1", port)
    assert "ssid and key are required" in await bridge.type("save")
    await bridge.stop()
    assert not bridge.config.exists()


async def test_the_password_is_never_shown(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        text = await bridge.type("key outra-senha-secreta") + await bridge.type("show") + await bridge.type("status")
        assert "secreta" not in text and "senha" not in text
        assert "(set, hidden)" in text
        assert "Rede de Teste" in text


@pytest.mark.parametrize("line", [
    "allow 300.1.1.1", "allow 1.2.3", "allow 1.2.3.4,", "allow 1.2.3.4x", "allow 1.1.1.1,1.1.1.2,1.1.1.3,1.1.1.4,1.1.1.5", "allow 0.0.0.0",
    "key curta", f"key {'a' * 64}", f"ssid {'a' * 33}", "ssid ", "uart 3", "uart 0", "baud 12", "port 0", "port 70000", "port 1x",
    "mac 01:02:03:04:05:06", "mac 00:02:03:04:05", "mac 00:02:03:04:05:06:07", "nada disso",
])
async def test_bad_settings_are_refused(tmp_path, radio, line):
    bridge = Bridge(tmp_path, radio.port)
    await bridge.start()
    before = await bridge.type("show")
    assert "invalid" in await bridge.type(line)
    assert await bridge.type("show") == before
    await bridge.stop()


async def test_line_too_long_is_discarded_whole(tmp_path, radio):
    bridge = Bridge(tmp_path, radio.port)
    await bridge.start()
    assert "line too long" in await bridge.type("ssid " + "a" * 400)
    assert "ok" in await bridge.type("ssid depois")
    await bridge.stop()


async def test_corrupted_flash_goes_back_to_not_configured(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        await bridge.stop()
        saved = bytearray(bridge.config.read_bytes())
        saved[50] ^= 1
        bridge.config.write_bytes(saved)
        bridge.output = ""
        await bridge.start()
        assert "not configured" in bridge.output


async def test_every_byte_crosses_both_ways(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        data = os.urandom(20000)
        started = asyncio.get_running_loop().time()
        writer.write(data)
        radio.writer.write(data[::-1])
        assert await asyncio.wait_for(reader.readexactly(len(data)), 20) == data[::-1]
        await until(lambda: len(radio.received) >= len(data), 20, "bytes no rádio")
        assert radio.received == data
        assert asyncio.get_running_loop().time() - started < 2.5 * len(data) / 11520
        metrics = await bridge.metrics()
        assert metrics["zbridge_to_zigbee_bytes_total"] == metrics["zbridge_from_zigbee_bytes_total"] == len(data)
        assert metrics["zbridge_from_zigbee_discarded_bytes_total"] == 0


async def test_an_ash_frame_arrives_quickly_and_in_one_piece(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        await until(lambda: radio.writer)
        frame = b"\x01" * 60 + b"\x7e"
        pieces, delays = 0, []
        for _ in range(50):
            sent = asyncio.get_running_loop().time()
            radio.writer.write(frame)
            got = b""
            while len(got) < len(frame):
                got += await reader.read(4096)
                pieces += 1
            delays.append(asyncio.get_running_loop().time() - sent)
            await asyncio.sleep(0.02)
        assert pieces <= 75
        assert sorted(delays)[25] < 0.02


async def test_only_the_allowed_address_gets_in(tmp_path, radio):
    async with running(tmp_path, radio.port, allow="10.1.2.3,127.0.0.2", **{"metrics-allow": "127.0.0.1"}) as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        writer.write(b"intruso")
        with pytest.raises((ConnectionError, asyncio.IncompleteReadError)):
            await reader.readexactly(1)
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port, local_addr=("127.0.0.2", 0))
        writer.write(b"dono")
        await until(lambda: radio.received == b"dono")
        metrics = await bridge.metrics()
        assert metrics['zbridge_denied_total{listener="zigbee"}'] == 1
        assert metrics["zbridge_client_connected"] == 1


async def test_a_refused_address_does_not_disturb_the_client(tmp_path, radio):
    async with running(tmp_path, radio.port, allow="127.0.0.2") as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port, local_addr=("127.0.0.2", 0))
        await until(lambda: radio.writer)
        for _ in range(20):
            _, other = await asyncio.open_connection("127.0.0.1", bridge.port)
            other.close()
        radio.writer.write(b"continua")
        assert await asyncio.wait_for(reader.readexactly(8), 5) == b"continua"
        assert (await bridge.metrics())["zbridge_client_takeovers_total"] == 0


async def test_empty_lists_refuse_everyone(tmp_path, radio):
    async with running(tmp_path, radio.port, allow="none", **{"metrics-allow": "none"}) as bridge:
        for port in (bridge.port, bridge.metrics_port):
            reader, _ = await asyncio.open_connection("127.0.0.1", port)
            with pytest.raises((ConnectionError, asyncio.IncompleteReadError)):
                await asyncio.wait_for(reader.readexactly(1), 5)


async def test_a_new_connection_replaces_the_old_one(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        old, _ = await asyncio.open_connection("127.0.0.1", bridge.port)
        await until(lambda: radio.writer)
        new, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        try:
            assert await asyncio.wait_for(old.read(), 5) == b""
        except ConnectionError:
            pass
        radio.writer.write(b"para o novo")
        assert await asyncio.wait_for(new.readexactly(11), 5) == b"para o novo"
        assert (await bridge.metrics())["zbridge_client_takeovers_total"] == 1


async def test_old_bytes_do_not_reach_the_next_client(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        await until(lambda: radio.writer)
        radio.writer.write(b"velho")
        await asyncio.sleep(0.2)
        reader, _ = await asyncio.open_connection("127.0.0.1", bridge.port)
        await until(lambda: bridge.process.returncode is None)
        await asyncio.sleep(0.1)
        radio.writer.write(b"novo")
        assert await asyncio.wait_for(reader.readexactly(4), 5) == b"novo"
        metrics = await bridge.metrics()
        assert metrics["zbridge_from_zigbee_discarded_bytes_total"] == 5
        assert metrics["zbridge_from_zigbee_bytes_total"] == 9, "conta também sem cliente: é assim que o roteiro confere a serial"


async def test_a_client_that_stops_reading_is_dropped(tmp_path, radio):
    async with running(tmp_path, radio.port, baud=921600) as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port, limit=1024)
        writer.transport.pause_reading()
        await until(lambda: radio.writer)
        flood = asyncio.create_task(_flood(radio))
        try:
            for _ in range(120):
                await asyncio.sleep(0.5)
                metrics = await bridge.metrics()
                if metrics["zbridge_client_stalls_total"]:
                    break
            assert metrics["zbridge_client_stalls_total"] == 1
            assert metrics["zbridge_client_connected"] == 0
        finally:
            flood.cancel()


async def _flood(radio):
    while True:
        radio.writer.write(bytes(8192))
        await radio.writer.drain()


async def test_metrics_endpoint_survives_bad_requests(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        assert (await bridge.http(b"GET / HTTP/1.1\r\n\r\n")).startswith("HTTP/1.1 404")
        assert (await bridge.http(b"POST /metrics HTTP/1.1\r\n\r\n")).startswith("HTTP/1.1 404")
        try:
            assert await bridge.http(b"GET /metrics HTTP/1.1\r\nX: " + b"a" * 5000) == ""
        except ConnectionError:
            pass
        assert await bridge.http(b"GET /metr") == "", "pedido incompleto tem que cair por tempo"
        padded = b"GET /metrics HTTP/1.1\r\nHost: x\r\nX-Longo: " + b"a" * 900 + b"\r\n\r\n"
        assert (await bridge.http(padded)).startswith("HTTP/1.1 200")
        assert "zbridge_from_zigbee_silence_seconds" not in await bridge.metrics(), "sem byte nenhum não há silêncio a medir"


async def test_status_on_the_console_matches_the_endpoint(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        text = await bridge.type("status")
        names = set(re.findall(r"^(zbridge_\w+)", text, re.M))
        assert names == {name.split("{")[0] for name in await bridge.metrics()}


async def test_without_network_it_retries_and_then_reboots(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        bridge.link_down.touch()
        await until(lambda: "offline" in bridge.output)
        assert await bridge.exited() == 42
        assert bridge.output.count("[wifi restart]") == 3


async def test_a_short_outage_does_not_reboot(tmp_path, radio):
    async with running(tmp_path, radio.port) as bridge:
        for _ in range(3):
            bridge.link_down.touch()
            await asyncio.sleep(2)
            bridge.link_down.unlink()
            await asyncio.sleep(0.5)
        assert bridge.process.returncode is None
        assert bridge.output.count("online") == 4
        assert (await bridge.metrics())["zbridge_wifi_restarts_total"] >= 3


async def test_it_announces_itself_while_online(tmp_path, radio):
    said = tmp_path / "announces"
    bridge = Bridge(tmp_path, radio.port, ZB_ANNOUNCES=str(said))
    try:
        await bridge.configure(allow="127.0.0.1,192.0.2.5", **{"metrics-allow": "127.0.0.1,192.0.2.8"})
        await until(lambda: said.read_text().count("\n") >= 4, what="anúncios repetidos")
        assert set(said.read_text().splitlines()) == {"announce 127.0.0.1 192.0.2.5 127.0.0.1 192.0.2.8"}
        assert (await bridge.metrics())["zbridge_announces_total"] >= 3
        bridge.link_down.touch()
        await until(lambda: "offline" in bridge.output)
        before = said.read_text()
        await asyncio.sleep(0.8)
        assert said.read_text() == before
        bridge.link_down.unlink()
        await until(lambda: len(said.read_text()) > len(before), what="anúncio ao voltar")
    finally:
        await bridge.stop()


async def test_a_port_in_use_is_retried(tmp_path, radio):
    port = free_port()
    blocker = await asyncio.start_server(lambda *_: None, "127.0.0.1", port)
    async with running(tmp_path, radio.port, port=port) as bridge:
        blocker.close()
        await blocker.wait_closed()
        await asyncio.sleep(0.5)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"entrou")
        await until(lambda: radio.received == b"entrou")


def order(name, body):
    return f"POST /{name} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\nContent-Type: text/plain\r\n\r\n{body}".encode()


def ask(name):
    return f"GET /{name} HTTP/1.1\r\nHost: x\r\n\r\n".encode()


class Panel:
    """O que o alto-falante e os LEDs fizeram, na ordem."""

    def __init__(self, folder):
        self.file = folder / "panel"

    def lines(self, kind):
        text = self.file.read_text() if self.file.exists() else ""
        return [line for line in text.splitlines() if line.startswith(kind)]

    @property
    def sound(self):
        return (self.lines("som") or ["som nenhum"])[-1]

    async def leds(self, seconds):
        """Os estados que aparecem nesse tempo, e quantas vezes mudaram."""
        before = len(self.lines("led"))
        await asyncio.sleep(seconds)
        lines = self.lines("led")
        return set(lines[max(before - 1, 0):]) or {"led 0 0"}, len(lines) - before


@contextlib.asynccontextmanager
async def with_panel(folder, radio, start_ms=0, configured=True, **env):
    """A ponte com o som de ligar no lugar, como o empacotador faz."""
    binary = folder / "zbridge"
    binary.write_bytes(pack.add_sounds(BINARY.read_bytes(), (bytes(32), bytes(start_ms * 16 * 2))))
    binary.chmod(0o755)
    bridge = Bridge(folder, radio.port, binary, ZB_PANEL=str(folder / "panel"), **env)
    try:
        await (bridge.configure() if configured else bridge.start())
        yield bridge, Panel(folder)
    finally:
        await bridge.stop()


async def test_the_siren_plays_and_stops_by_itself(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        assert (await bridge.http(ask("siren"))).endswith('{"on":false,"remaining":0,"silent":false}')
        assert not panel.lines("som")
        assert (await bridge.http(order("siren", "on 2 30"))).endswith('{"on":true,"remaining":2,"silent":false}')
        assert (await bridge.metrics())["zbridge_siren_on"] == 1
        states, changes = await panel.leds(1.6)
        assert states == {"led 0 0", "led 0 1"} and 4 <= changes <= 6, "vermelho piscando rápido"
        await until(lambda: panel.sound == "som nenhum", what="silêncio no fim do prazo")
        assert panel.lines("som") == ["som 0 30", "som nenhum"]
        assert (await bridge.http(ask("siren"))).endswith('{"on":false,"remaining":0,"silent":false}')
        assert (await bridge.metrics())["zbridge_siren_on"] == 0


async def test_the_siren_can_be_stopped_and_plays_from_the_console(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        assert (await bridge.http(order("siren", "on"))).endswith('{"on":true,"remaining":60,"silent":false}')
        assert (await bridge.http(order("siren", "off"))).endswith('{"on":false,"remaining":0,"silent":false}')
        await until(lambda: panel.lines("som") == ["som 0 100", "som nenhum"])
        assert '"on":true' in await bridge.type("siren on 5 10")
        await until(lambda: panel.sound == "som 0 10", what="sirene pedida pelo console")
        assert '"on":false' in await bridge.type("siren off")
        assert "SECONDS" in await bridge.type("siren alta")


@pytest.mark.parametrize("name, body", [("siren", body) for body in (
    "", "ON", "on ", "on 0", "on 601", "on 5 0", "on 5 101", "on 5 10 1", "on  5", "on -5", "on 5x", "one", "off ")] + [
    (name, body) for name in ("silent", "led") for body in ("", "ON", "on ", "on 1", "auto", "blue on")])
async def test_bad_orders_are_refused(tmp_path, radio, name, body):
    async with running(tmp_path, radio.port) as bridge:
        before = await bridge.http(ask(name))
        assert (await bridge.http(order(name, body))).startswith("HTTP/1.1 400")
        assert await bridge.http(ask(name)) == before


async def test_silent_mode_mutes_the_siren_and_survives_a_restart(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        assert (await bridge.http(ask("silent"))).endswith('{"on":false}')
        await bridge.http(order("siren", "on"))
        await until(lambda: panel.sound == "som 0 100")
        assert (await bridge.http(order("silent", "on"))).endswith('{"on":true}')
        await until(lambda: panel.sound == "som nenhum")
        assert (await bridge.http(ask("siren"))).endswith(',"silent":true}')
        assert "led 0 1" in (await panel.leds(0.5))[0], "calada, a sirene ainda pisca"
        await bridge.stop()
        await bridge.start()
        await until(lambda: "online" in bridge.output)
        assert '{"on":true}' in await bridge.type("silent")
        assert '{"on":false}' in await bridge.type("silent off")
        await bridge.http(order("siren", "on 9 40"))
        await until(lambda: panel.sound == "som 0 40")


@pytest.mark.parametrize("reason, silent, plays", [("power-on", False, True), ("power-on", True, False), ("watchdog-or-reboot", False, False)])
async def test_the_start_sound_plays_once_when_someone_plugs_the_hub(tmp_path, radio, reason, silent, plays):
    async with with_panel(tmp_path, radio, start_ms=600, ZB_RESET=reason) as (bridge, panel):
        if silent:
            await bridge.type("silent on")
            await bridge.stop()
            panel.file.unlink()
            bridge.output = ""
            await bridge.start()
            await until(lambda: "online" in bridge.output)
        await asyncio.sleep(1)
        bridge.link_down.touch()
        await until(lambda: "offline" in bridge.output)
        bridge.link_down.unlink()
        await until(lambda: bridge.output.count("online") == 2)
        await asyncio.sleep(0.3)
        assert panel.lines("som") == (["som 1 100", "som nenhum"] if plays else [])


async def test_the_leds_follow_the_manual(tmp_path, radio):
    async with with_panel(tmp_path, radio, configured=False) as (bridge, panel):
        states, changes = await panel.leds(2.5)
        assert states == {"led 0 0", "led 0 1"} and changes <= 3, "sem configuração: flash vermelho a cada segundo"
    (tmp_path / "link-down").touch()
    async with with_panel(tmp_path, radio, configured=False) as (bridge, panel):
        for line in ("ssid Rede", "key senha-de-teste", "allow 127.0.0.1", f"port {bridge.port}", f"metrics-port {bridge.metrics_port}"):
            await bridge.type(line)
        bridge.process.stdin.write(b"save\r")
        assert await bridge.exited() == 42
        panel.file.unlink()
        await bridge.start()
        states, changes = await panel.leds(2.5)
        assert states == {"led 0 0", "led 1 1"} and changes <= 3, "iniciando: lilás piscando"
        bridge.link_down.unlink()
        await until(lambda: "online" in bridge.output)
        await asyncio.sleep(0.1)
        assert await panel.leds(1.5) == ({"led 1 0"}, 0), "na rede: azul fixo"
        bridge.link_down.touch()
        await until(lambda: "offline" in bridge.output)
        await asyncio.sleep(0.1)
        states, changes = await panel.leds(1.5)
        assert states == {"led 0 0", "led 0 1"} and changes >= 3, "sem Wi-Fi: vermelho piscando rápido"


def ash(payload, control=0x25):
    """Quadro do EZSP como o Zigbee2MQTT manda, pelo UG101: embaralha, soma o CRC-CCITT e protege os bytes reservados."""
    mask, frame = 0x42, bytearray([control])
    for byte in payload:
        frame.append(byte ^ mask)
        mask = mask >> 1 ^ (0xB8 if mask & 1 else 0)
    frame += binascii.crc_hqx(bytes(frame), 0xFFFF).to_bytes(2, "big")
    return b"".join(bytes([0x7D, byte ^ 0x20]) if byte in b"\x7e\x7d\x11\x13\x18\x1a" else bytes([byte]) for byte in frame) + b"\x7e"


def permit_joining(seconds, sequence=7):
    return bytes([sequence, 0, 1, 0x22, 0, seconds])


async def test_the_blue_led_blinks_while_zigbee_accepts_new_devices(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        fixed = ({"led 1 0"}, 0)

        async def send(data):
            writer.write(data)
            await until(lambda: radio.received.endswith(data), what="bytes no rádio, sem mudança")
            await asyncio.sleep(0.05)

        broken = bytearray(ash(permit_joining(60)))
        broken[3] ^= 4
        for data in (broken, ash(permit_joining(60), control=0x81), ash(bytes([7, 0, 1, 0x23, 0, 60])), ash(permit_joining(60) + b"\0"),
                     b"\x7e" * 5, bytes(range(256)) * 3 + b"\x7e"):
            await send(data)
            assert await panel.leds(0.3) == fixed, data
        for piece in (ash(permit_joining(2))[:4], ash(permit_joining(2))[4:]):
            await send(piece)
        states, changes = await panel.leds(1.8)
        assert states == {"led 0 0", "led 1 0"} and 1 <= changes <= 2, "flash azul a cada segundo"
        await asyncio.sleep(0.3)
        assert await panel.leds(1.2) == fixed, "acabou o prazo"
        for sequence in range(256):
            await send(ash(permit_joining(0xFF if sequence % 2 == 0 else 0, sequence), control=sequence % 8 << 4))
        assert await panel.leds(1.2) == fixed
        await send(ash(permit_joining(0xFF)))
        assert (await panel.leds(1.2))[1] >= 1
        await send(ash(permit_joining(0)))
        assert await panel.leds(1.2) == fixed, "o Z2M fechou antes"
        writer.close()


async def test_the_leds_can_be_turned_off_for_good(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        assert (await bridge.http(ask("led"))).endswith('{"on":true}')
        assert (await bridge.http(order("led", "off"))).endswith('{"on":false}')
        await until(lambda: panel.lines("led")[-1] == "led 0 0")
        await bridge.http(order("siren", "on"))
        assert await panel.leds(0.8) == ({"led 0 0"}, 0)
        await bridge.stop()
        await bridge.start()
        await until(lambda: "online" in bridge.output)
        assert await panel.leds(0.5) == ({"led 0 0"}, 0)
        assert '{"on":true}' in await bridge.type("led on")
        await until(lambda: panel.lines("led")[-1] == "led 1 0")


@pytest.mark.parametrize("silent", [False, True])
async def test_the_main_button_stops_the_siren_at_once(tmp_path, radio, silent):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        await bridge.type(f"silent {'on' if silent else 'off'}")
        await bridge.http(order("siren", "on"))
        await until(lambda: "led 0 1" in panel.lines("led"))
        (tmp_path / "button-0").touch()
        await until(lambda: panel.lines("led")[-1] == "led 1 1", 1, "aviso de que o toque valeu")
        assert panel.sound == "som nenhum" and '"on":false' in await bridge.type("siren")
        await asyncio.sleep(3.3)
        (tmp_path / "button-0").unlink()
        await until(lambda: panel.lines("led")[-1] == "led 1 0")
        assert f'{{"on":{str(silent).lower()}}}' in await bridge.type("silent"), "o mesmo toque não faz duas coisas"


async def test_holding_the_main_button_switches_silent_mode(tmp_path, radio):
    async with with_panel(tmp_path, radio, start_ms=200, ZB_RESET="watchdog-or-reboot") as (bridge, panel):
        button = tmp_path / "button-0"
        button.touch()
        await asyncio.sleep(1)
        button.unlink()
        await asyncio.sleep(0.2)
        assert '{"on":false}' in await bridge.type("silent"), "toque curto não muda nada"
        for state, sounds in (("true", []), ("false", ["som 1 100", "som nenhum"])):
            button.touch()
            await until(lambda: panel.lines("led")[-1] == "led 1 1", 4, "aviso de que já pode soltar")
            await asyncio.sleep(0.5)
            assert f'{{"on":{state}}}' in await bridge.type("silent")
            assert panel.lines("som") == sounds
            button.unlink()
            await until(lambda: panel.lines("led")[-1] == "led 1 0")


async def test_holding_reset_only_restarts(tmp_path, radio):
    async with with_panel(tmp_path, radio) as (bridge, panel):
        config = bridge.config.read_bytes()
        button = tmp_path / "button-1"
        button.touch()
        await asyncio.sleep(1)
        button.unlink()
        await asyncio.sleep(0.2)
        assert bridge.process.returncode is None
        button.touch()
        assert await bridge.exited(5) == 42
        assert bridge.config.read_bytes() == config
        bridge.output = ""
        await bridge.start()
        await until(lambda: "online" in bridge.output)
        await asyncio.sleep(3.5)
        assert bridge.process.returncode is None, "botão preso desde a partida não reinicia sem parar"
        button.unlink()
        await asyncio.sleep(0.2)
        button.touch()
        assert await bridge.exited(5) == 42


async def test_an_order_waits_for_the_whole_body(tmp_path, radio):
    """O aiohttp, do Home Assistant, manda o cabeçalho e o corpo em pacotes separados."""
    async with running(tmp_path, radio.port) as bridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.metrics_port)
        head, body = order("siren", "on 7").split(b"\r\n\r\n")
        for piece in (head, b"\r\n\r\n", body[:1], body[1:]):
            writer.write(piece)
            await asyncio.sleep(0.05)
        assert b'{"on":true,"remaining":7,' in await reader.read()
        writer.close()


@pytest.mark.parametrize("name", ["siren", "silent", "led"])
async def test_who_reads_the_metrics_cannot_touch_the_panel(tmp_path, radio, name):
    async with running(tmp_path, radio.port, allow="10.1.2.3") as bridge:
        assert (await bridge.http(order(name, "on"))).startswith("HTTP/1.1 404")
        assert (await bridge.http(ask(name))).startswith("HTTP/1.1 404")
        assert (await bridge.metrics())["zbridge_siren_on"] == 0


async def test_who_controls_the_panel_does_not_need_the_metrics(tmp_path, radio):
    async with running(tmp_path, radio.port, **{"metrics-allow": "10.1.2.3"}) as bridge:
        assert (await bridge.http(order("siren", "on"))).startswith("HTTP/1.1 200")
        assert (await bridge.http(ask("outro"))).startswith("HTTP/1.1 404")
        assert (await bridge.http()).startswith("HTTP/1.1 404")
