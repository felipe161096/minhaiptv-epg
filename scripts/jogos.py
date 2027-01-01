#!/usr/bin/env python3
"""Agenda de futebol -> jogos.json, pro app Minha IPTV (aba "Jogos de Hoje").

Fonte: TheSportsDB, chave grátis "123": 30 consultas por minuto. A consulta por dia devolve no
máximo 3 jogos; a consulta por RODADA devolve todos. Por isso, pra cada liga: descobre a rodada
atual (próximo jogo da liga) e baixa essa e a seguinte. Aqui dá pra esperar entre uma consulta e
outra; na TV, as 22 consultas de uma vez estouravam o limite e a aba mostrava erro.

Formato: {"gerado": <seg>, "jogos": [{"i": início, "m": mandante, "v": visitante, "c": competição,
"l": liga, "r": rodada, "s": temporada, "pm": gols, "pv": gols, "st": situação,
"em": escudo, "ev": escudo}, ...]}
Uso: jogos.py jogos.json
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://www.thesportsdb.com/api/v1/json/123/"
LIGAS = {
    "4351": "Brasileirão Série A",
    "4404": "Brasileirão Série B",
    "4725": "Copa do Brasil",
    "5688": "Campeonato Carioca",
    "5767": "Campeonato Paulista",
    "5763": "Campeonato Mineiro",
    "5691": "Campeonato Gaúcho",
    "5766": "Campeonato Paranaense",
    "5684": "Campeonato Baiano",
    "5689": "Campeonato Cearense",
    "5768": "Campeonato Pernambucano",
    "5760": "Campeonato Goiano",
    "5687": "Campeonato Catarinense",
    "5764": "Campeonato Paraense",
    "5762": "Campeonato Mato-Grossense",
    "5677": "Campeonato Alagoano",
    "4501": "Libertadores",
    "4724": "Sul-Americana",
    "4332": "Serie A (Itália)",
    "4506": "Coppa Italia",
    "4480": "Champions League",
    "4481": "Europa League",
    "5071": "Conference League",
}
ESPERA_SEG = 2.5
DIAS_PRA_TRAS, DIAS_PRA_FRENTE = 1, 30


def consultar(caminho, **parametros):
    """Eventos da consulta; [] se não houver. Levanta erro só depois de 3 tentativas."""
    url = BASE + caminho + "?" + urllib.parse.urlencode(parametros)
    for tentativa in range(3):
        time.sleep(ESPERA_SEG if tentativa == 0 else 65)  # limite estourado: libera em 1 minuto
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "minhaiptv-epg"})
            with urllib.request.urlopen(pedido, timeout=30) as r:
                return (json.loads(r.read() or b"{}") or {}).get("events") or []
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            erro = e
    raise RuntimeError(f"{url}: {erro}")


def inicio(e):
    texto = e.get("strTimestamp") or f"{e.get('dateEvent')}T{e.get('strTime')}"
    try:
        return int(datetime.strptime(texto[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def montar(e, liga):
    i = inicio(e)
    if i is None or not e.get("strHomeTeam") or not e.get("strAwayTeam"):
        return None
    jogo = {"i": i, "m": e["strHomeTeam"], "v": e["strAwayTeam"], "c": LIGAS[liga], "l": liga}
    for chave, campo in (("r", "intRound"), ("s", "strSeason"), ("pm", "intHomeScore"), ("pv", "intAwayScore"), ("st", "strStatus"),
                         ("em", "strHomeTeamBadge"), ("ev", "strAwayTeamBadge")):
        if e.get(campo) not in (None, ""):
            jogo[chave] = str(e[campo])
    return jogo


def eventos_da_liga(liga, hoje, buscar=consultar):
    """Rodada atual e a seguinte, mais os jogos de hoje e amanhã (adiados mudam de data, não de rodada)."""
    eventos = []
    for d in (hoje, hoje + timedelta(days=1)):
        eventos += buscar("eventsday.php", d=d.isoformat(), l=liga)
    rodadas = []
    for e in buscar("eventsnextleague.php", id=liga) + eventos:
        r, s = str(e.get("intRound") or ""), e.get("strSeason")
        if r.isdigit() and int(r) > 0 and s:
            # A seguinte só em liga de pontos corridos: em mata-mata o número é um código (125, 150...).
            for n in (int(r), int(r) + 1) if int(r) < 60 else (int(r),):
                if (n, s) not in rodadas:
                    rodadas.append((n, s))
    for r, s in rodadas[:4]:
        eventos += buscar("eventsround.php", id=liga, r=r, s=s)
    return eventos


def gerar(agora=None, buscar=consultar):
    agora = agora or datetime.now(timezone.utc)
    de = agora.timestamp() - DIAS_PRA_TRAS * 86400
    ate = agora.timestamp() + DIAS_PRA_FRENTE * 86400
    jogos, falhas = {}, []
    for liga, nome in LIGAS.items():
        try:
            eventos = eventos_da_liga(liga, agora.date(), buscar)
        except RuntimeError as e:
            falhas.append(nome)
            print("aviso:", e)
            continue
        for e in eventos:
            j = montar(e, liga)
            if j and de <= j["i"] <= ate:
                jogos[e.get("idEvent") or (j["i"], j["m"])] = j  # o último vence: a rodada vem depois do dia
    if len(falhas) == len(LIGAS):
        sys.exit("nenhuma liga respondeu: não publica (o app continua com a agenda anterior)")
    return {"gerado": int(agora.timestamp()), "jogos": sorted(jogos.values(), key=lambda j: (j["i"], j["m"]))}


if __name__ == "__main__":
    agenda = gerar()
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(agenda, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(agenda['jogos'])} jogos")
    for j in agenda["jogos"][:40]:
        print(time.strftime("%d/%m %H:%M UTC", time.gmtime(j["i"])), j["c"], "-", j["m"], "x", j["v"])
