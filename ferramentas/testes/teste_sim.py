"""Hub de mentira num pty, com o que a sonda viu no hub de verdade: sem eco, aviso de senha antes de
cada comando, log jorrando a cada segundo e tambem no meio das respostas."""
import hashlib, os, pty, random, re, struct, subprocess, sys, threading, time, tty
from concurrent.futures import ThreadPoolExecutor
AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); M = 1 << 20
SENHA = b"\r\n[password]:password is wrong\r\nEnter the password,Please\r\n>"
LOG = b"".join(b"00000%d0: [12:0%d][ff ee dd][heartbeat key=SENHA-SECRETA]\r\n" % (i, i) for i in range(9)) * 2
class Hub(threading.Thread):
    def __init__(s, flash, tem_md=True, jorro=0, perde=0, reboot_em=None, mudo=False, troca=0):
        super().__init__(daemon=True); s.m, e = pty.openpty(); tty.setraw(e); s.e = e; s.porta = os.ttyname(e)
        s.f, s.tem_md, s.jorro, s.perde, s.reboot_em, s.mudo, s.troca = flash, tem_md, jorro, perde, reboot_em, mudo, troca
        s.r = random.Random(7); s.linhas = []; s.n = s.boots = s.acum = 0
        s.start()
        if jorro: threading.Thread(target=s.fundo, daemon=True).start()
    def fundo(s):
        while True: time.sleep(1); s.out(LOG)
    def out(s, b):
        while b: b = b[os.write(s.m, b):]
    def misturado(s, b):
        while s.jorro and s.acum + len(b) > s.jorro:
            c = s.r.randrange(len(b)); s.out(b[:c]); b = b[c:]; s.acum = -c
            for k in range(0, len(LOG), 300):
                s.out(LOG[k:k+300]); c = s.r.randrange(6); s.out(b[:c]); b = b[c:]
        s.acum += len(b); s.out(b)
    def run(s):
        buf = b""
        while True:
            try: d = os.read(s.m, 256)
            except OSError: return
            if s.mudo: continue
            for c in d:
                c = bytes([c])
                if s.perde and s.r.random() < s.perde: continue
                if c in b"\r\n":
                    if buf: s.linhas.append(buf.decode()); s.out(SENHA); s.cmd(buf)
                    s.out(b"\n?>"); buf = b""
                elif c in b"\x7f\x08": buf = buf[:-1]
                else: buf += c
    def cmd(s, b):
        m = re.match(rb"md=([0-9a-f]+),([0-9a-f]+)$", b)
        if not m or not s.tem_md: s.out(b"\nCommand not found!!\n"); return
        s.n += 1; a, n = int(m[1], 16) - 0x30000000, int(m[2], 16)
        if s.reboot_em == s.n:
            s.boots += 1; s.out(b"\r\n\r\nmd 0x%x" % a); time.sleep(.3)
            s.out(b"\r\nboot...\r\nssid=REDE key=SENHA-SECRETA\r\n"); return
        o = b"\r\n\r\nmd 0x%x 0x%x\r\n" % (a + 0x30000000, n)
        for i in range(n):
            if i % 10 == 0: o += b"%08d: " % i
            v = s.f[(a + i) % len(s.f)]
            if s.troca and s.r.random() < s.troca: v ^= 1
            o += b"%02x " % v
            if i % 10 == 9: o += b"\n\r"
        s.misturado(o + b"\n\rmd=OK\n")
def roda(*a): return subprocess.run([sys.executable, "-I", AQUI + "/copia_flash_wifi.py", *a], capture_output=True, text=True, timeout=280)
def flash(n, cab=None):
    f = bytearray(random.Random(1).randbytes(n))
    if cab is not None: f[cab:cab+28] = struct.pack("<7I", 0x30018000, 0x300d6000, 0xEDD1E164, 65536, 26, 4, 80)
    return f
def confere(nome, cond, r=None):
    if not cond: raise AssertionError((nome, r and (r.returncode, r.stdout[-300:], r.stderr[-300:])))
    print("ok  ", nome, flush=True); return 1
def tmp(n):
    p = "/tmp/simcopia-%d-%s" % (os.getpid(), n); return p
def limpa(h): return all(re.fullmatch(r"md=3[0-9a-f]{7},[0-9a-f]{1,3}", l) for l in h.linhas)
def t_teste(cab, txt, mib, jorro):
    h = Hub(flash(mib * M, cab), jorro=jorro); r = roda("teste", "--porta", h.porta)
    return confere("teste %d MiB, jorro %d, %s" % (mib, jorro, txt), r.returncode == 0 and "%d MiB" % mib in r.stdout and txt in r.stdout and "SENHA" not in r.stdout + r.stderr and limpa(h), r)
def t_semmd():
    h = Hub(flash(M), tem_md=False); r = roda("teste", "--porta", h.porta)
    return confere("sem md explica", r.returncode == 2 and "nao conhece" in r.stderr, r)
def t_mudo():
    h = Hub(flash(M), mudo=True); r = roda("teste", "--porta", h.porta)
    return confere("console mudo avisa", r.returncode == 2 and "nao respondeu" in r.stderr, r)
def t_vazia():
    h = Hub(bytearray(b"\xff" * M)); r = roda("teste", "--porta", h.porta)
    return confere("memoria vazia nao vira sucesso", r.returncode == 2, r)
def t_copia(nome, inicio=None, **kw):
    p = tmp(nome); h = Hub(flash(M, 0x24), **kw)
    if inicio is not None: open(p, "wb").write(h.f[:inicio] + b"lixo")
    r = roda("copiar", "--porta", h.porta, p); d = open(p, "rb").read(); modo = os.stat(p).st_mode & 0o777; os.remove(p)
    k = confere("copia %s identica, 600, so md chegou" % nome, r.returncode == 0 and d == h.f and modo == 0o600 and hashlib.sha256(h.f).hexdigest() in r.stdout and (kw.get("perde") or limpa(h)), r)
    if inicio: confere("copia continuou de onde parou", "Continuando" in r.stdout, r)
    confere("copia %s sem senha na saida" % nome, "SENHA" not in r.stdout + r.stderr and b"SENHA" not in d, r)
    if kw.get("reboot_em"): confere("houve reboot no meio", h.boots == 1)
    if kw.get("perde"): confere("letra perdida nunca vira outro comando valido", not [l for l in h.linhas if not re.match(r"[md=]?[md=]?=?[0-9a-f,md=]+$", l)], None); print("     comandos estragados:", len([l for l in h.linhas if not re.fullmatch(r"md=3[0-9a-f]{7},[0-9a-f]{1,3}", l)]))
    return k
def t_comparar():
    a, b = tmp("a"), tmp("b"); f = flash(M); open(a, "wb").write(f); open(b, "wb").write(f); r = roda("comparar", a, b)
    confere("comparar iguais", r.returncode == 0 and "IGUAIS" in r.stdout, r)
    f[0x9003] ^= 1; open(b, "wb").write(f); r = roda("comparar", a, b); os.remove(a); os.remove(b)
    return confere("comparar aponta o setor", r.returncode == 1 and "0x009000" in r.stdout, r)
if __name__ == "__main__":
    J = 11000
    casos = [lambda: t_teste(0x24, "assinado=nao", 2, 0), lambda: t_teste(0x64, "assinado=SIM", 4, J), lambda: t_teste(None, "NAO reconhecido", 4, J),
             t_semmd, t_mudo, t_vazia, t_comparar, lambda: t_copia("limpa"), lambda: t_copia("com log", jorro=J),
             lambda: t_copia("com log, letras perdidas e reboot", jorro=J, perde=2e-4, reboot_em=100), lambda: t_copia("retomada", inicio=M // 2 + 100, jorro=J)]
    with ThreadPoolExecutor(6) as ex:
        res = [ex.submit(c) for c in casos]; falhas = [x.exception() for x in res if x.exception()]
    for f in falhas: print("FALHA", f)
    print(len(casos) - len(falhas), "de", len(casos), "cenarios ok"); sys.exit(bool(falhas))
