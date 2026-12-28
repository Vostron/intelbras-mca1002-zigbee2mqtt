"""Grava o zbridge no bootloader de mentira do teste_volta.py e confere cada byte da flash e cada desfecho."""
import glob, os, random, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [AQUI, os.path.join(AQUI, "testes")]
import pack
from teste_volta import Boot, P as SOBRA
os.remove(SOBRA)
R = random.Random(4); IMG = R.randbytes(200000) + b"zbridge-original" + bytes(32) + R.randbytes(128000)
def copia(semente=1):
    f = bytearray(random.Random(semente).randbytes(4 << 20)); f[0x24:0x30] = (0x30021000).to_bytes(4, "little") + (0x30221000).to_bytes(4, "little") + (0xEDD1E164).to_bytes(4, "little")
    f[0x10000:0x10004] = b"\xff" * 4; f[0x21000 + 1339392:0x221000] = b"\0" * (0x200000 - 1339392); f[0x801C:0x8020] = b"\x80\x08\xb0\x5e"; return bytes(f)
C, OUTRA = copia(), copia(2); PAY = pack.pack(IMG, *pack.original_program(C)); AREA = PAY.ljust(0x200000, b"\0")
T = tempfile.mkdtemp(prefix="simgrava-")
for f in glob.glob(AQUI + "/*.py"): shutil.copy(f, T)
def roda(b, *a, cop=C, pac=pack.ota(PAY)):
    d = tempfile.mkdtemp(dir=T); open(d + "/c", "wb").write(cop); open(d + "/p", "wb").write(pac)
    r = subprocess.run([sys.executable, "-I", T + "/grava_zbridge.py", d + "/p", d + "/c", "--porta", b.porta, *a], capture_output=True, text=True, timeout=55); r.cru = glob.glob(d + "/partida-*"); return r
def t(nome, b, r, cod, texto, gravou):
    s = r.stdout + r.stderr; assert r.returncode == cod and texto in s and "SENHA" not in s, (nome, r)
    assert b.f[:0x21000] == bytes(0x21000) and b.f[0x21000:0x221000] == (AREA if gravou else bytes(0x200000)) and (b"meta_xmodem" in b.linhas) == gravou, nome
    assert len(r.cru) == (1 if gravou else 0) and all(os.stat(x).st_mode & 0o777 == 0o600 for x in r.cru), r.cru; print("ok  ", nome, flush=True)
BOA = b"bl start\nssid=X key=SENHA-SECRETA\r\nzbridge 0.3.3 starting\r\nsaving the original firmware: 0 of 1664 KiB\r\ntrial: any power cut brings the original firmware back. Type keep to stay\r\n"
def confere(): b = Boot(0x221000); t("so confere", b, roda(b), 0, "Nada foi gravado", False)
def grava(): b = Boot(0x221000, partida=BOA); r = roda(b, "--gravar"); t("grava e parte", b, r, 0, "ZBRIDGE NO AR", True); assert "saving the original" in r.stdout and b"SENHA" in open(r.cru[0], "rb").read()
def grava_tudo(): b = Boot(partida=BOA); r = roda(b, "--gravar"); assert r.returncode == 0 and b.f[0x21000:] == AREA + C[0x221000:], r; print("ok   bootloader que grava ate o fim da flash")
def atualiza(): b = Boot(0x221000, partida=b"zbridge 0.3.4 starting\r\nkept: this firmware stays, type original to go back\r\n"); r = roda(b, "--gravar"); t("atualiza um zbridge ja aprovado", b, r, 0, "JA APROVADO", True)
def sem_volta(): b = Boot(0x221000, partida=b"zbridge 0.3.3 starting\r\nWARNING: could not prepare the way back. Type\r\n"); t("nao guardou o original", b, roda(b, "--gravar"), 2, "nao guardou o original", True)
def erros(): b = Boot(0x221000, erra=.02, partida=BOA); t("com blocos recusados", b, roda(b, "--gravar"), 0, "ZBRIDGE NO AR", True)
def cortada():
    b = Boot(0x221000, partida=BOA, corta=0x90000); r = roda(b, "--gravar"); assert r.returncode == 2 and "sem programa" in r.stderr and b"meta_reboot" not in b.linhas, r
    t("cancelada no meio e refeita", b, roda(b, "--gravar"), 0, "ZBRIDGE NO AR", True)
def app(): b = Boot(app=True); t("recusa o console do programa original", b, roda(b, "--gravar"), 2, "nada foi feito", False)
def outra(): b = Boot(); t("recusa pacote de outra copia", b, roda(b, "--gravar", cop=OUTRA), 2, "nada foi feito", False)
def ruim(): p = bytearray(pack.ota(PAY)); p[900000] ^= 1; b = Boot(); t("recusa pacote estragado", b, roda(b, "--gravar", pac=bytes(p)), 2, "estragado", False)
def pendente(): b = Boot(aviso=b"\1" + bytes(15)); t("recusa com atualizacao pendente", b, roda(b, "--gravar"), 2, "pendente", False)
def sem(): b = Boot(); t("recusa pacote sem o original", b, roda(b, "--gravar", pac=pack.ota(IMG)), 2, "nao instale", False)
if __name__ == "__main__":
    with ThreadPoolExecutor(5) as e:
        for f in [e.submit(x) for x in (confere, grava, grava_tudo, atualiza, sem_volta, erros, cortada, app, outra, ruim, sem, pendente)]: f.result()
    shutil.rmtree(T)
