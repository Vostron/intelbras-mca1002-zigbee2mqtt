"""Bootloader de mentira, escrito a partir do codigo de maquina do bootloader do SDK: so le blocos em ordem,
ignora o que vem antes do programa e corta no limite dele."""
import binascii, os, pty, random, struct, subprocess, sys, termios, threading, time, tty
from concurrent.futures import ThreadPoolExecutor
AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class Boot(threading.Thread):
    def __init__(s, limite=4 << 20, erra=0, app=False, rx=None, partida=b"", corta=0, aviso=b"\xff" * 16):
        super().__init__(daemon=True); s.m, e = pty.openpty(); tty.setraw(e); s.e = e; s.porta = os.ttyname(e)
        s.f = bytearray(b"\0" * (4 << 20)); s.limite, s.erra, s.app, s.rx, s.partida, s.corta, s.aviso = limite, erra, app, rx, partida, corta, aviso; s.r = random.Random(5); s.linhas = []; s.start()
    def out(s, b):
        while b: b = b[os.write(s.m, b):]
    def um(s): return os.read(s.m, 1)[0]
    def n(s, k):
        b = b""
        while len(b) < k: b += os.read(s.m, k - len(b))
        return b
    def run(s):
        l = b""
        while True:
            try: c = bytes([s.um()])
            except OSError: return
            if c == b"?": s.out(b"\n\nUsage:\nmeta_xmodem   \nmeta_reboot   \n?>" if not s.app else b"\r\n[password]:password is wrong\r\n?>")
            elif c == b"\r":
                s.linhas.append(l)
                if l == b"meta_xmodem": s.xmodem()
                if l == b"meta_get fota": s.out(b"\r\n" + s.aviso)
                if l == b"meta_reboot" and s.partida: s.out(s.partida); s.app = b"Enter meta" not in s.partida
                l = b""; s.out(b"\n?>")
            elif c == b"\x7f": l = l[:-1]
            else: l += c; s.out(c)
    def xmodem(s):
        s.out(b"\nxmodem begin\n"); s.f[0x21000:s.limite] = b"\xff" * (s.limite - 0x21000)
        if s.rx:
            subprocess.run(["rx", "-b", "-c", s.rx], stdin=s.m, stdout=s.m, stderr=subprocess.DEVNULL); s.out(b"\nxmodem end, %d\n" % (4 << 20)); return
        r12, espera = 0, 1; s.out(b"C")
        while True:
            c = s.um()
            if c == 4: s.out(b"\x06"); break
            assert c == 2, c
            if s.corta and r12 >= s.corta: s.corta = 0; time.sleep(.2); termios.tcflush(s.m, termios.TCIFLUSH); s.out(b"\x18\x18\x18\nxmodem end, -3\n"); return
            q = s.n(1028); d = q[2:1026]
            if q[0] != 255 - q[1] or int.from_bytes(q[1026:], "big") != binascii.crc_hqx(d, 0) or s.r.random() < s.erra: s.out(b"\x15"); continue
            if q[0] == espera:
                k = min(1024, s.limite - r12)
                if k > 0:
                    if r12 >= 0x21000: s.f[r12:r12 + k] = d[:k]
                    r12 += k
                espera = (espera + 1) & 255
            s.out(b"\x06")
            if s.erra and s.r.random() < s.erra: pass
        s.out(b"\nxmodem end, %d\n" % r12)
def copia(prog=1300000):
    f = bytearray(random.Random(1).randbytes(4 << 20)); f[0x24:0x30] = struct.pack("<3I", 0x30021000, 0x30221000, 0xEDD1E164)
    f[0x21000 + prog:0x221000] = b"\0" * (0x200000 - prog); f[0x801C:0x8020] = struct.pack("<I", 0x5EB00880); return bytes(f)
C = copia(); P = "/tmp/simvolta-%d.bin" % os.getpid(); open(P, "wb").write(C)
def roda(b, *a): return subprocess.run([sys.executable, "-I", AQUI + "/volta_xmodem.py", P, "--porta", b.porta, *a], capture_output=True, text=True, timeout=110)
def certo(nome, limite=4 << 20, **k):
    b = Boot(limite, **k); r = roda(b, "--gravar")
    assert r.returncode == 0 and b.f[0x21000:limite] == C[0x21000:limite] and not any(b.f[:0x21000]) and not any(b.f[limite:]), (nome, r)
    assert b.linhas[-1] == b"meta_reboot" or b.linhas, b.linhas; print("ok  ", nome)
def so_confere():
    b = Boot(); r = roda(b); assert r.returncode == 0 and b"meta_xmodem" not in b.linhas and not any(b.f), r; print("ok   sem --gravar nada muda")
def app():
    b = Boot(app=True); r = roda(b, "--gravar"); assert r.returncode == 2 and b"meta_xmodem" not in b.linhas and "nada foi feito" in r.stderr, r; print("ok   recusa o console do programa original")
def apagaria():
    c = bytearray(C); c[0x801C:0x8020] = struct.pack("<I", 1); q = P + ".apaga"; open(q, "wb").write(c)
    b = Boot(); v = subprocess.run([sys.executable, "-I", AQUI + "/volta_xmodem.py", q, "--porta", b.porta, "--gravar"], capture_output=True, text=True, timeout=30); os.remove(q)
    assert v.returncode == 2 and not b.linhas and "flash inteira" in v.stderr, v; print("ok   recusa bootloader que apagaria tudo")
def lrzsz():
    b = Boot(rx=P + ".rx"); r = roda(b, "--gravar"); assert r.returncode == 0 and open(P + ".rx", "rb").read() == C, r; os.remove(P + ".rx"); print("ok   aceito pelo receptor XMODEM do lrzsz")
if __name__ == "__main__":
    with ThreadPoolExecutor(6) as e:
        for f in [e.submit(certo, "flash inteira"), e.submit(certo, "limite no fim do programa", 0x221000), e.submit(certo, "com blocos recusados", erra=.02), e.submit(so_confere), e.submit(app), e.submit(apagaria), e.submit(lrzsz)]: f.result()
    os.remove(P)
