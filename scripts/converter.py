#!/usr/bin/env python3
"""guide.xml (XMLTV gerado pelo grabber) -> epg.json pequeno pro app Minha IPTV.

Formato: {"gerado": <seg unix>, "canais": {"RedeGlobo.br": [{"i": ini, "f": fim, "t": "título", "c": "F", "m": "https://..."}, ...]}}
c = gênero, só quando a fonte informa: F filme, S série/novela, E esporte, N notícia, I infantil, D documentário.
m = imagem do programa, quando a fonte tem e só nas próximas HORAS_COM_IMAGEM (o arquivo vai pra TVs com 1 GB).
Mantém de 1h atrás até HORAS_A_FRENTE. O GitHub atrasa o agendamento em até umas 7h (visto em
2026-12-24) e o app guarda o arquivo por algumas horas: com só 30h, o guia acabava às 19h da Itália.
Uso: converter.py guide.xml epg.json
"""
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime

HORAS_A_FRENTE = 44
TITULO_MAX = 90
HORAS_COM_IMAGEM = 26
IMAGEM_MAX = 300

# Ordem importa: "Film/Animazione" é filme, "Serie/Bambini" é série.
GENEROS = [
    ("F", r"\bfilme?s?\b|cinema|movie|pel[ií]cula"),
    ("E", r"sport|esporte|deporte|futebol|calcio|f[úu]tbol"),
    ("S", r"s[ée]rie|fiction|novela|telefilm|sitcom|soap"),
    ("N", r"not[ií]ci|news|jornal|telegiornale|informazione|informa[çc]"),
    ("I", r"infant|kids|bambini|ragazzi|desenho|cartoon|animat|animaz|anima[çc]"),
    ("D", r"document"),
]


def seg(valor):
    return int(datetime.strptime(valor.strip(), "%Y%m%d%H%M%S %z").timestamp())


def genero(categorias):
    texto = " ".join(c for c in categorias if c).lower()
    for letra, rx in GENEROS:
        if re.search(rx, texto):
            return letra
    return None


def imagem(el):
    """Endereço da imagem do programa: <image>...</image> ou <icon src="..."/>, conforme a fonte."""
    icone = el.find("icon")
    url = (el.findtext("image") or (icone.get("src") if icone is not None else "") or "").strip()
    if not url.startswith(("https://", "http://")) or len(url) > IMAGEM_MAX:
        return None
    # A MEO manda a imagem na largura pedida: o card da TV tem uns 340 px.
    return url.replace("width=1920", "width=480")


def converter(entrada, agora=None):
    agora = int(agora if agora is not None else time.time())
    ini, fim = agora - 3600, agora + HORAS_A_FRENTE * 3600
    canais = {}
    for _, el in ET.iterparse(entrada, events=("end",)):
        if el.tag != "programme":
            continue
        try:
            i, f = seg(el.get("start", "")), seg(el.get("stop", ""))
        except ValueError:
            el.clear()
            continue
        canal = el.get("channel", "").split("@")[0]
        titulo = " ".join((el.findtext("title") or "").split())[:TITULO_MAX]
        if canal and titulo and f > ini and i < fim and f > i:
            p = {"i": i, "f": f, "t": titulo}
            g = genero([c.text for c in el.findall("category")])
            if g:
                p["c"] = g
            m = imagem(el) if i < agora + HORAS_COM_IMAGEM * 3600 else None
            if m:
                p["m"] = m
            canais.setdefault(canal, {})[i] = p  # dedup por horário de início
        el.clear()
    return {"gerado": agora, "canais": {c: [p[k] for k in sorted(p)] for c, p in sorted(canais.items())}}


def main(entrada, saida):
    epg = converter(entrada)
    total = sum(len(v) for v in epg["canais"].values())
    if not epg["canais"]:
        sys.exit("guide.xml sem nenhum programa — não publica (o app continua com o de ontem)")
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(epg, f, ensure_ascii=False, separators=(",", ":"))
    grupos = {}
    for c in epg["canais"]:
        k = "pluto" if c.startswith("plu-") else c.rsplit(".", 1)[-1]
        grupos[k] = grupos.get(k, 0) + 1
    com_imagem = sum("m" in p for v in epg["canais"].values() for p in v)
    print(f"{len(epg['canais'])} canais, {total} programas, {com_imagem} com imagem — {grupos}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
