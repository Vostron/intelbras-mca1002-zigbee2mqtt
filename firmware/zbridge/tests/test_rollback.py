"""A volta ao firmware original, com falta de energia em cada gravação possível e o bootloader do fabricante imitado."""

import asyncio
import hashlib
import struct
import sys
from pathlib import Path

import pytest
from zbridge_process import BINARY, Bridge, until

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ferramentas"))
import pack  # noqa: E402

ORIGINAL = bytes(range(1, 251)) * 41
FILL = b"\x5a"


@pytest.fixture(scope="module", autouse=True)
def packed(tmp_path_factory):
    path = tmp_path_factory.mktemp("image") / "zbridge"
    path.write_bytes(pack.pack(BINARY.read_bytes(), ORIGINAL, FILL))
    path.chmod(0o755)
    return path


def power_on(folder):
    """O que o bootloader faz ao ligar. Devolve o programa regravado, ou None se segue com o nosso."""
    (folder / "trap").unlink(missing_ok=True)
    return bootloader(folder)


def bootloader(folder):
    assert not (folder / "trap").exists(), "o bootloader pararia no console"
    flag, image, info = folder / "flag", folder / "ota.bin", folder / "ota_info.bin"
    if not flag.exists() or flag.read_bytes() != b"1":
        return None
    flag.write_bytes(b"")
    if not info.exists() or hashlib.md5(image.read_bytes()).digest() != info.read_bytes():
        return None
    return image.read_bytes()


def is_original(program):
    return program == ORIGINAL.ljust(len(ORIGINAL) + -len(ORIGINAL) % 4096, FILL)


async def run(packed, folder, *lines, wait=None, **env):
    """Liga, digita e devolve (saída, código). Sem código de saída, a energia cai no fim."""
    bridge = Bridge(folder, 1, packed, **env)
    try:
        await bridge.start()
    except AssertionError:
        if bridge.process.returncode is None:
            raise
    for line in lines:
        if bridge.process.returncode is None:
            await bridge.type(line)
    if wait:
        await until(lambda: wait() or bridge.process.returncode is not None)
    if "[reboot]" in bridge.output:
        await bridge.exited()
    code = bridge.process.returncode
    await bridge.stop()
    return bridge.output, code


async def test_a_power_cut_during_the_trial_brings_the_original_back(tmp_path, packed):
    output, _ = await run(packed, tmp_path)
    assert "trial" in output
    assert is_original(power_on(tmp_path))


async def test_a_requested_restart_stays_in_the_trial(tmp_path, packed):
    _, code = await run(packed, tmp_path, "reboot")
    assert code == 42 and bootloader(tmp_path) is None
    output, _ = await run(packed, tmp_path)
    assert "trial" in output and is_original(power_on(tmp_path))


async def test_keep_survives_power_cuts_and_original_goes_back(tmp_path, packed):
    output, _ = await run(packed, tmp_path, "keep")
    assert "kept" in output
    for _ in range(3):
        assert power_on(tmp_path) is None
        output, _ = await run(packed, tmp_path)
        assert "trial" not in output
    output, code = await run(packed, tmp_path, "original")
    assert code == 42 and bootloader(tmp_path) is None
    output, code = await run(packed, tmp_path)
    assert "in a row failed" not in output and code == 42 and is_original(bootloader(tmp_path))
    output, _ = await run(packed, tmp_path)
    assert "trial" in output, "uma instalação nova começa em teste"


async def test_an_asked_return_that_does_not_fit_is_given_up(tmp_path, packed):
    await run(packed, tmp_path, "keep")
    (tmp_path / "ota_info.bin").unlink()
    assert (await run(packed, tmp_path, "original"))[1] == 42
    output, code = await run(packed, tmp_path, ZB_FLASH_FULL="1")
    assert code is None and "staying" in output and "kept" in output and power_on(tmp_path) is None
    output, code = await run(packed, tmp_path)
    assert code is None and "staying" not in output, "não insiste a cada partida"


async def test_keep_twice_changes_nothing(tmp_path, packed):
    output, _ = await run(packed, tmp_path, "keep", "keep")
    assert "nothing to keep" in output and power_on(tmp_path) is None


async def test_five_bad_starts_give_the_hub_back(tmp_path, packed):
    await run(packed, tmp_path, "keep")
    for _ in range(5):
        assert power_on(tmp_path) is None
        await run(packed, tmp_path)
    assert power_on(tmp_path) is None
    output, code = await run(packed, tmp_path)
    assert "5 starts in a row failed" in output and code == 42
    assert is_original(bootloader(tmp_path))


async def test_a_stable_start_clears_the_count(tmp_path, packed):
    state = tmp_path / "zbridge.state"
    await run(packed, tmp_path, "keep")
    for _ in range(2):
        await run(packed, tmp_path)
    assert struct.unpack("<2I", state.read_bytes())[1] == 2
    await run(packed, tmp_path, wait=lambda: state.read_bytes()[4:] == bytes(4))
    assert struct.unpack("<2I", state.read_bytes())[1] == 0


@pytest.fixture
async def radio_port():
    """Um rádio que não diz nada: a ponte só segue se conseguir abrir a serial."""
    server = await asyncio.start_server(lambda reader, writer: None, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1]
    server.close()


async def prepare(folder, packed, radio_port, *lines):
    """Grava a rede e digita as linhas; a energia cai no fim."""
    bridge = Bridge(folder, radio_port, packed)
    await bridge.configure()
    for line in lines:
        await bridge.type(line)
    await bridge.stop()


@pytest.fixture
def lost(tmp_path, packed, radio_port):
    """Hub com rede, em teste ou já aprovado e estável, que perde a rede. Devolve a saída depois da queda."""
    async def scenario(*lines, stable=False, siren=False, back_after=None):
        state = tmp_path / "zbridge.state"
        await prepare(tmp_path, packed, radio_port, *lines)
        bridge = Bridge(tmp_path, radio_port, packed)
        await bridge.start()
        try:
            await until(lambda: "online" in bridge.output)
            if stable:
                await until(lambda: state.read_bytes()[4:] == bytes(4))
            if siren:
                await bridge.type("siren on 60 1")
            start, bridge.output = asyncio.get_running_loop().time(), ""
            bridge.link_down.touch()
            if back_after:
                await asyncio.sleep(back_after)
                bridge.link_down.unlink()
                await asyncio.sleep(1.5)
                return bridge.output, bridge.process.returncode, None
            code = await bridge.exited()
            return bridge.output, code, asyncio.get_running_loop().time() - start
        finally:
            await bridge.stop()

    return scenario


async def test_a_lost_network_restarts_the_chip_soon(lost, tmp_path):
    output, code, took = await lost("keep", stable=True)
    assert code == 42 and took < 2 and "[wifi restart]" not in output
    assert power_on(tmp_path) is None


async def test_a_network_back_in_time_does_not_restart(lost):
    output, code, _ = await lost("keep", stable=True, back_after=0.4)
    assert code is None and "online" in output


@pytest.mark.parametrize("options", [{}, {"siren": True, "stable": True}])
async def test_the_restart_waits_when_it_would_do_harm(lost, options):
    """Logo depois de ligar ele contaria como partida ruim; com a sirene tocando, calaria a sirene."""
    _, code, took = await lost("keep", **options)
    assert code == 42 and took > (3 if options else 1)


async def test_during_the_trial_a_lost_network_takes_the_long_way(lost, tmp_path, packed):
    output, code, took = await lost()
    assert code == 42 and took > 3 and output.count("[wifi restart]") == 3
    assert is_original(bootloader(tmp_path))


async def test_an_access_point_off_for_long_never_gives_the_hub_back(tmp_path, packed, radio_port):
    await prepare(tmp_path, packed, radio_port, "keep")
    (tmp_path / "link-down").touch()
    for _ in range(7):
        assert power_on(tmp_path) is None
        bridge = Bridge(tmp_path, radio_port, packed)
        await bridge.start()
        assert await bridge.exited() == 42
        assert "failed" not in bridge.output
        await bridge.stop()
    assert power_on(tmp_path) is None


async def test_without_room_for_the_original_it_warns_and_does_not_arm(tmp_path, packed):
    output, _ = await run(packed, tmp_path, "original", ZB_FLASH_FULL="1")
    assert "WARNING" in output and "staying" in output and power_on(tmp_path) is None


async def test_image_without_original(tmp_path):
    output, _ = await run(BINARY, tmp_path, "keep", "original")
    assert output.count("carries no original") == 2 and "nothing to keep" in output
    assert not (tmp_path / "flag").exists()


@pytest.mark.parametrize("before, line", [((), None), ((), "reboot"), ((), "keep"), (("keep",), "original"), ((), "original")])
async def test_power_cut_at_every_write(tmp_path, packed, before, line):
    """Onde quer que a energia caia, ao religar o hub está com o original ou com o nosso em teste ou aprovado."""
    async def scenario(cut):
        folder = tmp_path / str(cut)
        folder.mkdir()
        if before:
            await run(packed, folder, *before)
        _, code = await run(packed, folder, *([line] if line else []), ZB_CUT=str(cut))
        program = power_on(folder)
        if program is None:
            output, _ = await run(packed, folder)
            if "going back" in output:
                program = bootloader(folder)
                assert program and line == "original", cut
            else:
                assert ("trial" in output) != (folder / "zbridge.state").exists(), cut
                program = power_on(folder)
                assert (program is None) == (folder / "zbridge.state").exists(), cut
        assert program is None or is_original(program), cut
        return code == 9

    cuts = await asyncio.gather(*(scenario(cut) for cut in range(1, 18)))
    assert cuts[0] and not cuts[-1], "os cortes têm de cobrir a primeira gravação e passar da última"


async def test_a_crash_before_the_way_back_is_ready_stops_at_the_bootloader_console(tmp_path, packed):
    """Trava antes de cada gravação da primeira partida: ou o console do bootloader abre, ou o original volta."""
    async def scenario(write):
        folder = tmp_path / str(write)
        folder.mkdir()
        output, code = await run(packed, folder, ZB_CRASH=str(write))
        assert (folder / "trap").exists() == (code == 7), write
        assert code == 7 or ("trial" in output and is_original(bootloader(folder))), write
        return code == 7

    crashes = await asyncio.gather(*(scenario(write) for write in range(1, 14)))
    assert crashes[0] and not crashes[-1]


@pytest.mark.parametrize("before", [(), ("keep",)])
async def test_the_owner_can_open_the_bootloader_console(tmp_path, packed, before):
    _, code = await run(packed, tmp_path, *before, "bootloader")
    assert code == 42 and (tmp_path / "trap").exists()
