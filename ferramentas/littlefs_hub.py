"""Leitor de littlefs v2 em Python puro: lista os arquivos da copia da flash, le o conteudo deles e conta os blocos."""

import struct
import zlib

BLOCO, INICIO = 4096, 0x221000
FOLGA = 16  # blocos que sobram livres depois do pacote; o hub ainda grava arquivos dele durante a instalacao


class Area:
    def __init__(self, dados):
        self.d, self.total = dados, len(dados) // BLOCO

    def bloco(self, n):
        if not 0 <= n < self.total:
            raise ValueError("bloco %d fora da area" % n)
        return self.d[n * BLOCO:(n + 1) * BLOCO]

    def registros(self, n):
        """Registros confirmados por CRC de um bloco de metadados, ou None."""
        b = self.bloco(n)
        crc, anterior, pos = zlib.crc32(b[:4]), 0xFFFFFFFF, 4
        prontos, abertos = None, []
        while pos + 4 <= BLOCO:
            tag = struct.unpack_from(">I", b, pos)[0] ^ anterior
            if tag >> 31:
                break
            tipo, ident, tam = tag >> 20 & 0x7FF, tag >> 10 & 0x3FF, tag & 0x3FF
            tam = 0 if tam == 0x3FF else tam
            if pos + 4 + tam > BLOCO:
                break
            crc = zlib.crc32(b[pos:pos + 4], crc)
            dado = b[pos + 4:pos + 4 + tam]
            anterior = tag
            if tipo >> 8 == 5:
                if struct.unpack("<I", dado[:4])[0] != crc ^ 0xFFFFFFFF:
                    break
                anterior ^= (tipo & 1) << 31
                crc = 0
                prontos = (prontos or []) + abertos
                abertos = []
            else:
                crc = zlib.crc32(dado, crc)
                abertos.append((tipo, ident, dado))
            pos += 4 + tam
        return None if prontos is None else (struct.unpack_from("<I", b)[0], prontos)

    def par(self, a, b):
        """Entradas [nome, tipo, estrutura] e a cauda (par, dura) do bloco mais novo do par."""
        validos = [r for r in (self.registros(a), self.registros(b)) if r]
        if not validos:
            raise ValueError("par de metadados %d,%d invalido" % (a, b))
        if len(validos) == 2 and (validos[1][0] - validos[0][0]) & 0x80000000 == 0:
            validos.reverse()
        entradas, cauda = [], None
        for tipo, ident, dado in validos[0][1]:
            if tipo == 0x401:
                entradas.insert(ident, [None, None, None])
            elif tipo == 0x4FF:
                del entradas[ident]
            elif tipo >> 8 == 0:
                while ident >= len(entradas):
                    entradas.append([None, None, None])
                entradas[ident][:2] = [dado, tipo]
            elif tipo >> 8 == 2:
                entradas[ident][2] = (tipo, dado)
            elif tipo >> 8 == 6:
                p = struct.unpack("<2I", dado)
                cauda = (None if 0xFFFFFFFF in p else p, tipo & 1)
        return entradas, cauda

    def pares(self):
        p, vistos = (0, 1), []
        while p and p not in vistos:
            vistos.append(p)
            _, cauda = self.par(*p)
            p = cauda[0] if cauda else None
        return vistos

    def raiz(self):
        raizes = [p for p in self.pares() if any(t == 0xFF for _, t, _ in self.par(*p)[0])]
        if not raizes:
            raise ValueError("a area de arquivos nao tem superbloco")
        return raizes[-1]

    def arquivos(self, p=None, pasta="/"):
        """Cada arquivo como (caminho, tamanho, ultimo bloco); os pequenos moram nos metadados e nao tem bloco."""
        p = p or self.raiz()
        while p:
            entradas, cauda = self.par(*p)
            for nome, tipo, estrutura in entradas:
                if tipo == 1 and estrutura:
                    dentro = estrutura[0] == 0x201
                    ultimo, tamanho = (None, len(estrutura[1])) if dentro else struct.unpack("<2I", estrutura[1])
                    yield pasta + nome.decode("latin-1"), tamanho, ultimo
                elif tipo == 2 and estrutura:
                    yield from self.arquivos(struct.unpack("<2I", estrutura[1]), pasta + nome.decode("latin-1") + "/")
            p = cauda[0] if cauda and cauda[1] else None

    def conteudo(self, tamanho, ultimo):
        """Um arquivo grande e uma lista de blocos de tras para a frente: cada um comeca com ponteiros para os anteriores."""
        partes, bloco = [], ultimo
        for n in range(blocos_de(tamanho) - 1, -1, -1):
            b = self.bloco(bloco)
            partes.append(b[4 * (n & -n).bit_length():])
            bloco = struct.unpack_from("<I", b)[0]
        return b"".join(reversed(partes))[:tamanho]

    def usados(self):
        return 2 * len(self.pares()) + sum(blocos_de(t) for _, t, ultimo in self.arquivos() if ultimo is not None)

    def livres(self):
        """Blocos livres depois de apagado o pacote da ultima atualizacao, que o proprio hub apaga antes de baixar outro."""
        velhos = sum(blocos_de(t) for nome, t, ultimo in self.arquivos() if nome == "/ota.bin" and ultimo is not None)
        return self.total - self.usados() + velhos


def blocos_de(tamanho):
    n = 0
    while tamanho > 0:
        tamanho -= BLOCO - 4 * (n & -n).bit_length()
        n += 1
    return n
