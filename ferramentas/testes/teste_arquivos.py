"""Compara o leitor puro com a biblioteca oficial (littlefs-python) em areas de arquivos sorteadas."""
import random
import sys
from pathlib import Path

from littlefs import LittleFS
from littlefs.context import UserContext

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import littlefs_hub as puro  # noqa: E402

N = 479
for semente in range(12):
    r = random.Random(semente)
    ctx = UserContext(N * 4096)
    fs = LittleFS(context=ctx, mount=False, block_size=4096, block_count=N, read_size=256, prog_size=256, cache_size=256,
                  lookahead_size=16, block_cycles=r.choice((5, 20, 500)), disk_version=0x00020000)
    fs.format()
    fs.mount()
    for pasta in ("cfg", "voz", "voz/pt"):
        fs.mkdir(pasta)
    nomes = ["%s%s%d.bin" % (r.choice(("", "cfg/", "voz/", "voz/pt/")), r.choice(("a", "longo_nome_de_arquivo_")), i) for i in range(30)]
    feitos = set()
    for _ in range(r.choice((40, 200, 500))):
        nome = r.choice(nomes)
        if r.random() < 0.25:
            try:
                fs.remove(nome)
                feitos.discard(nome)
            except FileNotFoundError:
                pass
        else:
            with fs.open(nome, "ab" if r.random() < 0.5 and nome in feitos else "wb") as f:
                feitos.add(nome)
                f.write(r.randbytes(r.choice((0, 10, 200, 3000, 4096, 9000, 30000))))
    area = puro.Area(bytes(ctx.buffer))
    achados = {nome: (tamanho, ultimo) for nome, tamanho, ultimo in area.arquivos()}
    certo = {pasta.rstrip("/") + "/" + a for pasta, _, arqs in fs.walk("/") for a in arqs}
    assert set(achados) == certo, semente
    for nome, (tamanho, ultimo) in achados.items():
        with fs.open(nome, "rb") as f:
            dados = f.read()
        assert len(dados) == tamanho and (ultimo is None or area.conteudo(tamanho, ultimo) == dados), (semente, nome)
    assert area.usados() == fs.used_block_count, (semente, area.usados(), fs.used_block_count)
    print("ok", semente, len(certo), "arquivos,", area.usados(), "blocos")
