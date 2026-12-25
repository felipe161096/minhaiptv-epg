#!/usr/bin/env python3
"""Monta o custom.channels.xml do grabber do iptv-org.

- Brasil, Itália e Portugal: pra cada canal que tem stream no iptv-org (os mesmos que
  aparecem no app Minha IPTV), escolhe a 1ª fonte de guia que conhece o canal, na ordem
  de preferência de FONTES. Chave no guia = id do iptv-org (RedeGlobo.br).
- Pluto TV (Brasil e Itália): o próprio link do canal traz o código dele na Pluto
  (jmp2.uk/plu-<código>.m3u8). Chave no guia = "plu-<código>", porque muitos canais da
  Pluto não têm cadastro no iptv-org.

Uso: montar_canais.py <grabber/sites> <saida.xml>
"""
import re
import sys
import urllib.request

BASE = "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/"
FONTES = {
    "br": ["mi.tv/mi.tv_br.channels.xml", "meuguia.tv/meuguia.tv.channels.xml"],
    # Itália: fontes oficiais primeiro. A SuperGuidaTV não devolveu nada na 1ª
    # execução (2026-11-17) — fica por último, só pros canais que nenhuma outra tem.
    "it": [
        "raiplay.it/raiplay.it.channels.xml",
        "mediasetinfinity.mediaset.it/mediasetinfinity.mediaset.it.channels.xml",
        "guidatv.sky.it/guidatv.sky.it.channels.xml",
        "superguidatv.it/superguidatv.it.channels.xml",
    ],
    "pt": [
        "rtp.pt/rtp.pt.channels.xml",
        "meo.pt/meo.pt.channels.xml",
        "tvi.iol.pt/tvi.iol.pt.channels.xml",
    ],
}
PLUTO = ["br", "it"]
CANAL = re.compile(r"<channel\b([^>]*)>([^<]*)</channel>")
ATTR = re.compile(r'(\w+)="([^"]*)"')


def baixar(lista):
    return urllib.request.urlopen(f"{BASE}{lista}.m3u", timeout=60).read().decode("utf-8")


def ler_fonte(sites_dir, fonte):
    try:
        xml = open(f"{sites_dir}/{fonte}", encoding="utf-8").read()
    except FileNotFoundError:
        print(f"aviso: fonte {fonte} não existe mais no grabber, pulando")
        return []
    return [(dict(ATTR.findall(attrs)), nome) for attrs, nome in CANAL.findall(xml)]


def linha(a, nome, chave):
    # valores já vêm escapados do XML de origem: copia como estão
    return (
        f'  <channel site="{a["site"]}" site_id="{a["site_id"]}" '
        f'lang="{a.get("lang", "")}" xmltv_id="{chave}">{nome}</channel>'
    )


def canais_do_pais(pais, m3u, sites_dir):
    faltam = {m.split("@")[0] for m in re.findall(r'tvg-id="([^"]+)"', m3u) if m}
    total, linhas = len(faltam), []
    for fonte in FONTES[pais]:
        antes = len(linhas)
        for a, nome in ler_fonte(sites_dir, fonte):
            base = a.get("xmltv_id", "").split("@")[0]
            if base in faltam:
                faltam.discard(base)
                linhas.append(linha(a, nome, a["xmltv_id"]))
        print(f"{pais}: {fonte}: {len(linhas) - antes} canais")
    print(f"{pais}: {total - len(faltam)} de {total} canais com guia")
    return linhas


def canais_pluto(pais, m3u, sites_dir):
    codigos = set(re.findall(r"/plu-([0-9a-f]{24})\.m3u8", m3u))
    linhas = []
    for a, nome in ler_fonte(sites_dir, f"pluto.tv/pluto.tv_{pais}.channels.xml"):
        if a.get("site_id") in codigos:
            codigos.discard(a["site_id"])
            linhas.append(linha(a, nome, f'plu-{a["site_id"]}'))
    print(f"pluto {pais}: {len(linhas)} canais ({len(codigos)} sem guia)")
    return linhas


def main(sites_dir, saida):
    linhas = []
    for pais in FONTES:
        linhas += canais_do_pais(pais, baixar(pais), sites_dir)
    for pais in PLUTO:
        linhas += canais_pluto(pais, baixar(f"{pais}_pluto"), sites_dir)
    if not linhas:
        sys.exit("nenhum canal encontrado — estrutura do grabber mudou?")
    with open(saida, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channels>\n' + "\n".join(linhas) + "\n</channels>\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
