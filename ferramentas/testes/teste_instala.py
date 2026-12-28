"""Hub de mentira que baixa o pacote aos pedacos, como o cliente do fabricante, e responde como o programa original."""
import os, pty, re, subprocess, sys, threading, time, tty, urllib.request
AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [AQUI, os.path.join(AQUI, "testes")]
import pack, random
R = random.Random(4); IMG = R.randbytes(200000) + b"zbridge-original" + bytes(32) + R.randbytes(128000); ORIG = R.randbytes(1300000) + b"x"
PAY = pack.pack(IMG, ORIG, b"\0"); P = "/tmp/simota-%d" % os.getpid(); open(P + ".bin", "wb").write(pack.ota(PAY))
def baixa(url, passo=4096):
    """Como o hub: primeiro so o cabecalho de 84 bytes, depois o resto por faixas."""
    def faixa(a, b): return urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=%d-%d" % (a, b)}), timeout=10).read()
    n = int.from_bytes(faixa(0, 83)[4:8], "little"); return b"".join(faixa(84 + i, min(84 + i + passo, 84 + n) - 1) for i in range(0, n, passo))
class Hub(threading.Thread):
    def __init__(s, fim=b"trial: any power cut brings the original firmware back", tem_ota=True):
        super().__init__(daemon=True); s.m, e = pty.openpty(); tty.setraw(e); s.e = e; s.porta = os.ttyname(e); s.fim, s.tem, s.linhas = fim, tem_ota, []; s.start()
        threading.Thread(target=s.log, daemon=True).start()
    def log(s):
        while True: time.sleep(.5); s.out(b"[log] key=SENHA-SECRETA\r\n")
    def out(s, b): os.write(s.m, b)
    def run(s):
        l = b""
        while True:
            try: c = os.read(s.m, 1)
            except OSError: return
            if c == b"\x7f": l = l[:-1]; continue
            if c != b"\r": l += c; continue
            if l: s.linhas.append(l.decode()); s.out(b"\r\n[password]:password is wrong\r\n")
            if l.startswith(b"AT+OTA") and not s.tem: s.out(b"Command not found!!\n")
            elif l.startswith(b"AT+OTASET"): s.out(b"\n" + l.split(b"=")[0] + b"=OK\n")
            elif l == b"AT+OTASTART":
                ip, porta, _ = [x for x in s.linhas if "SERVER" in x][-1].split("=")[1].split(","); arq = [x for x in s.linhas if "PARAM" in x][-1].split("=")[1]
                for p in (0, 30, 100): s.out(b"\rpercentage: %d\n" % p)
                s.ok = baixa("http://%s:%s/%s.bin" % (ip, porta, arq)) == PAY; s.out(b"ota pass: 0\n" if s.ok else b"ota fail: 1\n")
            elif l == b"AT+OTAREBOOT": time.sleep(1); s.out(b"bl start\nssid=X key=SENHA-SECRETA\n" + s.fim + b"\r\nzbridge 0.3.0\r\n> ")
            l = b""; s.out(b"\n?>")
def roda(h, *a, pac=P + ".bin", hub="127.0.0.1"): return subprocess.run([sys.executable, "-I", AQUI + "/instala_ota.py", pac, "--hub", hub, "--porta", h.porta, *a], capture_output=True, text=True, timeout=60)
def t(nome, r, cod, texto):
    assert r.returncode == cod and texto in r.stdout + r.stderr and "SENHA" not in r.stdout + r.stderr, (nome, r); print("ok  ", nome, flush=True)
h = Hub(); t("confere sem gravar", roda(h), 0, "Nada foi gravado"); assert not [x for x in h.linhas if "OTA" in x], h.linhas
h = Hub(); t("instala com o cliente do fabricante", roda(h, "--gravar"), 0, "ZBRIDGE NO AR"); assert h.ok
t("programa sem AT+OTA", roda(Hub(tem_ota=False), "--gravar"), 2, "nada foi gravado")
t("travou no bootloader", roda(Hub(fim=b"Enter meta interface"), "--gravar"), 2, "volta_xmodem")
b = bytearray(open(P + ".bin", "rb").read()); b[900000] ^= 1; open(P + ".ruim", "wb").write(b); t("pacote estragado", roda(Hub(), "--gravar", pac=P + ".ruim"), 2, "estragado")
i = pack.ota(IMG); open(P + ".sem", "wb").write(i); t("pacote sem o original", roda(Hub(), "--gravar", pac=P + ".sem"), 2, "nao instale")
for x in ("bin", "ruim", "sem"): os.path.exists(P + "." + x) and os.remove(P + "." + x)
