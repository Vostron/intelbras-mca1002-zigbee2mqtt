"""Hub de mentira com os dois consoles: o do programa (sem eco, senha, log) e o do bootloader (com eco)."""
import fcntl, os, pty, re, struct, subprocess, sys, threading, time, tty
AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class Hub(threading.Thread):
    def __init__(s, tem_meta=True, preso=False, veloc=115200, ja=False):
        super().__init__(daemon=True); s.m, e = pty.openpty(); tty.setraw(e); s.e = e; s.porta = os.ttyname(e)
        s.veloc = veloc; s.reg, s.meta, s.tem_meta, s.preso, s.linhas = 0x25 if ja else 0x21, ja, tem_meta, preso, []; s.start(); threading.Thread(target=s.log, daemon=True).start()
    def log(s):
        while True:
            time.sleep(.7)
            if not s.meta: s.out(b"[log] key=SENHA-SECRETA\r\n")
    def certa(s): return struct.unpack("4I20s2I", fcntl.ioctl(s.e, 0x802C542A, bytes(44)))[5] == (s.veloc if s.meta else 115200)
    def out(s, b): os.write(s.m, b if s.certa() else bytes(x & 0x88 for x in b[:len(b) // 3]))
    def boot(s):
        time.sleep(.5); s.meta = s.tem_meta and bool(s.reg & 4)
        s.out(b"\nEnter meta interface\n?>" if s.meta else b"ssid=REDE key=SENHA-SECRETA\r\n")
    def run(s):
        l = b""
        while True:
            try: c = os.read(s.m, 1)
            except OSError: return
            if not s.certa(): l += b"\0"; continue
            if c == b"?" and l: l += c; continue
            if c == b"?" : s.out(b"\n\nUsage:\nmeta_xmodem  \nmeta_reboot  \n?>" if s.meta else b"\nAT+REBOOT\n?>"); continue
            if c == b"\x7f": l = l[:-1]; continue
            if c != b"\r":
                l += c
                if s.meta: s.out(c)
                continue
            if l: s.linhas.append((s.meta, l))
            if not s.meta and l: s.out(b"\r\n[password]:password is wrong\r\n")
            m, w = re.fullmatch(rb"regr=ccb0b0c0,1", l), re.fullmatch(rb"regw=ccb0b0c0,([0-9a-f]{8})", l)
            if m: s.out(b"\n0xCCB0B0C0 = 0x%08x\n" % s.reg)
            if w and not s.preso: s.reg = int(w[1], 16)
            if l == b"AT+REBOOT" and not s.meta: s.boot()
            elif l == b"meta_reboot" and s.meta: s.reg &= ~4; s.boot()
            l = b""; s.out(b"\n?>")
def roda(h, *a): return subprocess.run([sys.executable, "-I", AQUI + "/ensaio_bootloader.py", "--porta", h.porta, *a], capture_output=True, text=True, timeout=150)
def t(nome, h, cod, texto, reg, *a):
    r = roda(h, *a); assert h.meta == ("--ficar" in a); assert r.returncode == cod and texto in r.stdout + r.stderr and h.reg == reg and "SENHA" not in r.stdout + r.stderr, (nome, r, h.linhas, hex(h.reg)); print("ok  ", nome, flush=True)
ts = [threading.Thread(target=t, args=a) for a in (("abre e volta", Hub(), 0, "HUB DE VOLTA AO NORMAL", 0x21),
     ("console a 460800", Hub(veloc=460800), 0, "HUB DE VOLTA AO NORMAL", 0x21), ("console a 750000", Hub(veloc=750000), 0, "HUB DE VOLTA AO NORMAL", 0x21), ("ja no bootloader", Hub(veloc=460800, ja=True), 0, "HUB DE VOLTA AO NORMAL", 0x21),
     ("para no console com --ficar", Hub(veloc=460800), 0, "parado nele", 0x25, "--ficar"), ("bootloader sem console", Hub(tem_meta=False), 2, "nao abriu", 0x25), ("bit que nao liga", Hub(preso=True), 2, "segue normal", 0x21))]
[x.start() for x in ts]; [x.join() for x in ts]
