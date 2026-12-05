#!/usr/bin/env python3
"""Limpa o micro-cache de páginas do nginx quando o Frappe Builder publica.

Dono: Téo. Contexto: o nginx guarda cada página por 60 s e entrega a cópia velha uma vez
antes de renovar (`nginx/frappe-builder.conf` do kit). Sem esta limpeza, quem
publica e recarrega a página vê a versão anterior.

Como funciona:
- Segue o access log do nginx do Builder, a partir do fim, e reabre depois do logrotate.
- Gatilho: POST/PUT/DELETE com resposta 2xx em `/api/method/run_doc_method` (Publish e Unpublish
  do editor e do `bin/builder_page.py`) ou em `/api/resource/Builder Page`. O nginx só grava a
  linha depois da resposta, e o Frappe já gravou e limpou o próprio cache da rota nesse ponto.
- Ação: apaga do cache do nginx as entradas de página de todos os hosts. Assets (`/assets`,
  `/files`, `/builder_assets`) ficam. Repete a limpeza 5 s depois, para pegar a visita que
  começou antes do commit e terminou depois da primeira limpeza.
- A próxima visita busca a página no Frappe, que responde do próprio cache Redis.

Só lê arquivo local e apaga arquivo de cache: não chama API, não tem custo.

Uso:
    frappe-builder-cache-purga.py            # serviço (systemd)
    frappe-builder-cache-purga.py --agora    # limpa uma vez e sai
"""

from __future__ import annotations

import os
import re
import sys
import time

LOG = os.environ.get("MM_PURGA_LOG", "/var/log/nginx/frappe-builder.access.log")
CACHE = os.environ.get("MM_PURGA_CACHE", "/var/cache/nginx/frappe")
REPETE_S = 5.0
ESPERA_S = 0.5

GATILHO = re.compile(
    r'"(?:POST|PUT|DELETE) [^/" ]+/api/(?:method/run_doc_method|resource/Builder(?: |%20)Page)[^"]*"'
    r" args=\S+ 2\d\d "
)
ESTATICOS = ("/assets/", "/files/", "/builder_assets/")


def _diz(msg: str) -> None:
    print(msg, flush=True)


def eh_gatilho(linha: str) -> bool:
    return bool(GATILHO.search(linha))


def _chave(caminho: str) -> str | None:
    try:
        with open(caminho, "rb") as f:
            cabeca = f.read(4096)
    except OSError:
        return None
    i = cabeca.find(b"\nKEY: ")
    if i < 0:
        return None
    fim = cabeca.find(b"\n", i + 6)
    return cabeca[i + 6 : fim if fim > 0 else None].decode("utf-8", "replace")


def eh_pagina(chave: str) -> bool:
    caminho = "/" + chave.split("/", 1)[1] if "/" in chave else "/"
    return not caminho.startswith(ESTATICOS)


def limpa(raiz: str = CACHE) -> tuple[int, int]:
    """Apaga as entradas de página. Devolve (apagadas, mantidas)."""
    apagadas = mantidas = 0
    for pasta, _, arquivos in os.walk(raiz):
        for nome in arquivos:
            if "." in nome:  # arquivo temporário do nginx (use_temp_path=off)
                continue
            caminho = os.path.join(pasta, nome)
            chave = _chave(caminho)
            if chave is None:
                continue
            if not eh_pagina(chave):
                mantidas += 1
                continue
            try:
                os.unlink(caminho)
                apagadas += 1
            except FileNotFoundError:
                pass
    return apagadas, mantidas


def _abre(do_fim: bool):
    f = open(LOG, "r", encoding="utf-8", errors="replace")
    if do_fim:
        f.seek(0, os.SEEK_END)
    return f, os.fstat(f.fileno()).st_ino


def segue() -> None:
    f, inode = _abre(do_fim=True)
    _diz(f"seguindo {LOG}; cache {CACHE}")
    repetir_em: float | None = None
    while True:
        linha = f.readline()
        if linha:
            if not linha.endswith("\n"):  # linha incompleta: espera o resto
                f.seek(f.tell() - len(linha.encode("utf-8", "replace")))
                time.sleep(ESPERA_S)
                continue
            if eh_gatilho(linha):
                a, m = limpa()
                pedido = linha.split('"', 2)[1] if linha.count('"') >= 2 else "?"
                _diz(f"publicação: {pedido} -> {a} páginas apagadas, {m} assets mantidos")
                repetir_em = time.monotonic() + REPETE_S
            continue

        if repetir_em is not None and time.monotonic() >= repetir_em:
            a, _ = limpa()
            _diz(f"repetição: {a} páginas apagadas")
            repetir_em = None

        try:
            st = os.stat(LOG)
            if st.st_ino != inode or st.st_size < f.tell():
                f.close()
                f, inode = _abre(do_fim=False)
                _diz("log rotacionado: reaberto")
                continue
        except FileNotFoundError:
            pass
        time.sleep(ESPERA_S)


def main(argv: list[str]) -> int:
    if "--agora" in argv:
        a, m = limpa()
        _diz(f"{a} páginas apagadas, {m} assets mantidos")
        return 0
    segue()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
