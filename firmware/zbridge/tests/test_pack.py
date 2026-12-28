"""O pacote de instalação: mapa da flash, descritor e cabeçalho do FOTA."""

import hashlib
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from littlefs import LittleFS

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ferramentas"))
import pack  # noqa: E402

IMAGE = b"programa" * 1000 + pack.MARK + bytes(32) + b"dados" * 99 + pack.SOUNDS_MARK + bytes(16) + b"fim"
ORIGINAL = b"\x01original\xff\xff\x02" * 5000


def dump(program=ORIGINAL, start=0x30021000, flag=b"\xff" * 4, fill=b"\0"):
    data = bytearray(b"\xff" * pack.FLASH_SIZE)
    data[0x21000:0x221000] = fill * 0x200000
    struct.pack_into("<3I", data, 0x24, start, 0x30221000, pack.MAGIC)
    data[0x10000:0x10004] = flag
    data[0x21000:0x21000 + len(program)] = program
    data[0x221000:0x221100] = b"arquivos do hub e senha".ljust(256, b".")
    return bytes(data)


@pytest.mark.parametrize("fill", [b"\0", b"\xff"])
def test_what_is_restored_is_the_backup_byte_by_byte(fill):
    backup = dump(fill=fill)
    packed = pack.pack(IMAGE, *pack.original_program(backup))
    offset, size, total, byte, md5 = struct.unpack_from("<4I16s", packed, IMAGE.index(pack.MARK) + 16)
    restored = packed[offset:offset + size].ljust(total, bytes([byte]))
    assert offset % 4096 == size % 4096 == total % 4096 == 0 and total == size
    assert restored == backup[0x21000:0x21000 + total] and hashlib.md5(restored).digest() == md5


def test_package_has_only_the_program():
    assert b"senha" not in pack.pack(IMAGE, *pack.original_program(dump()))


def test_ota_header():
    header = pack.ota(b"abc")
    assert struct.unpack_from("<5I", header) == (0x84848711, 3, 0, 1, 0)
    assert header[20:52] == b"900150983cd24fb0d6963f7d28e17f72" and header[52:84] == b"0" * 32 and header[84:] == b"abc"


@pytest.mark.parametrize("bad", [dump()[:-1], dump(start=0x30018000), dump(flag=b"\1\0\0\0"), bytes(pack.FLASH_SIZE)])
def test_wrong_backup_is_refused(bad):
    with pytest.raises(SystemExit):
        pack.original_program(bad)


def test_packing_twice_or_without_a_place_is_refused():
    with pytest.raises(SystemExit):
        pack.pack(pack.pack(IMAGE, ORIGINAL, b"\0"), ORIGINAL, b"\0")
    with pytest.raises(SystemExit):
        pack.pack(b"sem lugar", ORIGINAL, b"\0")


def tone(frequency, frames):
    """MP3 no formato do hub: 16 kHz, estéreo, 64 kbit/s, quadros de 288 bytes."""
    source = f"sine=frequency={frequency}:sample_rate=16000:duration=8"
    mp3 = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-ac", "2", "-b:a", "64k", "-reservoir", "0", "-write_xing", "0", "-id3v2_version", "0",
                          "-f", "mp3", "pipe:"], stdout=subprocess.PIPE, check=True).stdout
    return mp3[20 * pack.FRAME:(20 + frames) * pack.FRAME]


def disk(files, used=0):
    """A área de arquivos do hub, com a biblioteca oficial do littlefs. Enche até `used` blocos."""
    fs = LittleFS(block_size=4096, block_count=479, read_size=256, prog_size=256, cache_size=256, disk_version=0x00020000)
    fs.mkdir("voz")
    for name, data in files.items():
        with fs.open(name, "wb") as file:
            file.write(data)
    n = 0
    while fs.used_block_count < used:
        with fs.open(f"cheio{n}", "wb") as file:
            file.write(b"x" * 4000)
        n += 1
    return bytes(fs.context.buffer).ljust(pack.FLASH_SIZE - pack.FILES, b"\xff")


@pytest.fixture(scope="module")
def mp3():
    return tone(500, 27), tone(1000, 60)


@pytest.fixture
def sounds_file(mp3, monkeypatch):
    """O 001.mp3 de um hub, com os dois sons conhecidos nas posições certas."""
    for name, sound in zip(("SIREN", "START"), mp3):
        offset, size, _ = getattr(pack, name)
        assert len(sound) == size
        monkeypatch.setattr(pack, name, (offset, size, hashlib.sha256(sound).hexdigest()))
    siren, start = mp3
    return (b"\xaa" * pack.START[0] + start).ljust(pack.SIREN[0], b"\xbb") + siren + b"\xcc" * 5000


def strongest(sound):
    """Frequência pela contagem de passagens por zero, longe das pontas."""
    samples = struct.unpack(f"<{len(sound) // 2}h", sound)[4000:12000]
    return sum(a < 0 <= b for a, b in zip(samples, samples[1:])) * 2


def test_the_sounds_come_out_of_the_backup_whole(sounds_file):
    siren, start = pack.original_sounds(pack.Area(disk({"outro.bin": bytes(90000), "voz/001.mp3": sounds_file})))
    assert len(siren) == 27 * 576 * 2 and len(start) == 60 * 576 * 2
    assert abs(strongest(siren) - 500) <= 4 and abs(strongest(start) - 1000) <= 4


def test_the_package_points_to_the_sounds_and_still_restores_the_original():
    sounds = (b"\1\2" * 777, b"\3\4" * 555)
    packed = pack.pack(pack.add_sounds(IMAGE, sounds), *pack.original_program(dump()))
    table = struct.unpack_from("<4I", packed, packed.index(pack.SOUNDS_MARK) + 16)
    for sound, at, samples in zip(sounds, table[::2], table[1::2]):
        assert at % 2 == 0 and packed[at:at + samples * 2] == sound
    offset, size, total, byte, md5 = struct.unpack_from("<4I16s", packed, packed.index(pack.MARK) + 16)
    assert total == size and hashlib.md5(packed[offset:offset + size]).digest() == md5


def test_other_sounds_are_not_used(sounds_file):
    broken = bytearray(sounds_file)
    broken[0xE8E0 + 600] ^= 1
    for files in ({"voz/001.mp3": bytes(broken)}, {"curto.mp3": b"abc"}, {}):
        assert pack.original_sounds(pack.Area(disk(files))) == []


def test_sounds_twice_or_without_a_place_are_refused():
    with pytest.raises(SystemExit):
        pack.add_sounds(pack.add_sounds(IMAGE, (b"ab", b"cd")), (b"ab", b"cd"))
    with pytest.raises(SystemExit):
        pack.add_sounds(b"sem lugar", (b"ab", b"cd"))


PROGRAM = bytes(range(1, 256)) * 5247  # 1.337.985 bytes, do tamanho do programa de verdade


def build(tmp_path, monkeypatch, area, *options, program=PROGRAM, image=352696):
    backup = bytearray(dump(program))
    backup[pack.FILES:] = area
    (tmp_path / "image").write_bytes(IMAGE.ljust(image, b"z"))
    (tmp_path / "dump").write_bytes(backup)
    monkeypatch.setattr(sys, "argv", ["pack.py", *(str(tmp_path / name) for name in ("image", "dump", "out")), *options])
    pack.main()
    payload = (tmp_path / "out").read_bytes()[84:]
    table = struct.unpack_from("<4I", payload, payload.index(pack.SOUNDS_MARK) + 16)
    return payload, [samples > 0 for samples in table[1::2]]


@pytest.mark.parametrize("used, options, sounds, network", [
    (24, (), [True, True], True),  # hub com espaço de sobra
    (40, (), [True, False], True),  # como o hub em que isto foi feito
    (47, (), [False, False], True),
    (60, (), [False, False], False),
    (40, ("--sons", "todos"), [True, True], False),
    (24, ("--sons", "nenhum"), [False, False], True),
])
def test_the_sounds_that_fit_go_in(tmp_path, monkeypatch, capsys, sounds_file, used, options, sounds, network):
    payload, inside = build(tmp_path, monkeypatch, disk({"voz/001.mp3": sounds_file}, used), *options)
    assert inside == sounds and ("instala_ota.py" in capsys.readouterr().out) == network
    assert (tmp_path / "out").stat().st_mode & 0o777 == 0o600
    # O teste de verdade: a biblioteca oficial grava o pacote na área, ou não consegue.
    fs = LittleFS(block_size=4096, block_count=479, read_size=256, prog_size=256, cache_size=256)
    while fs.used_block_count < used:
        with fs.open(f"f{fs.used_block_count}", "wb") as file:
            file.write(b"x" * 4000)
    if network:
        with fs.open("ota.bin", "wb") as file:
            file.write(payload)
        assert fs.used_block_count <= 479 - pack.FOLGA + 1


def test_a_hub_with_other_sounds_gets_a_package_without_them(tmp_path, monkeypatch):
    assert build(tmp_path, monkeypatch, disk({"voz/001.mp3": bytes(80000)}))[1] == [False, False]
    with pytest.raises(SystemExit, match="não são os que"):
        build(tmp_path, monkeypatch, disk({}), "--sons", "sirene")


def test_package_that_cannot_work_is_refused(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="não cabe na área do programa"):
        build(tmp_path, monkeypatch, disk({}), program=b"\x01" * 0x1D0000)
    with pytest.raises(SystemExit, match="a volta não funcionaria"):
        build(tmp_path, monkeypatch, disk({}, 140))
    assert not (tmp_path / "out").exists()
