#!/usr/bin/env python3
"""Filmes que podem ser vistos de graça, dentro da lei -> filmes.json, pro app Minha IPTV.

Quem diz que um filme é livre é o Wikidata, revisado pela comunidade: domínio público (P6216) ou
licença Creative Commons (P275). A licença escrita no Internet Archive NÃO serve pra isso: quem
preenche é quem enviou o arquivo, e lá "Sabrina" (1954) aparece como livre. O vídeo vem do Internet
Archive ou do Wikimedia Commons, que o próprio Wikidata aponta pra cada filme.
"Domínio público" aqui costuma ser o dos Estados Unidos; em outros países o prazo pode ser outro.

Formato: {"gerado": seg, "filmes": [{"id": "Q...", "t": título, "o": título original, "a": ano,
"d": minutos, "g": [gêneros], "l": idioma, "s": resumo, "r": direção, "p": pôster, "u": vídeo}, ...]}
Os mais conhecidos primeiro (número de Wikipédias que têm artigo sobre o filme).
Uso: filmes.py filmes.json
"""
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "MinhaIPTV-filmes/1.0 (https://github.com/felipe161096/minhaiptv-epg)"
MAX_FILMES = 1200
DURACAO_MINIMA = 4  # minutos; menos que isso é registro ou trecho

# filme, curta, animação, documentário, mudo, telefilme
TIPOS = ["Q11424", "Q24862", "Q202866", "Q93204", "Q226730", "Q506240"]
# CC BY 4.0/3.0, CC BY-SA 4.0/3.0, CC0
LICENCAS = "wd:Q20007257 wd:Q14947546 wd:Q18199165 wd:Q14946043 wd:Q6938433"
# Uma consulta por tipo, licença e fonte: numa só, passava dos 60 s que o Wikidata permite, e ele
# corta a resposta no meio (chega um JSON quebrado, sem código de erro).
CONSULTA = "SELECT ?f ?x ?n WHERE { ?f wdt:P31 wd:%s ; wdt:%s ?x . %s ?f wikibase:sitelinks ?n . }"
FONTES = {"ia": "P724", "v": "P10"}  # Internet Archive, vídeo no Commons
LIVRES = ["?f wdt:P6216 wd:Q19652 .", "VALUES ?lic { %s } ?f wdt:P275 ?lic ." % LICENCAS]

IDIOMAS = {"Q5146": "pt", "Q750553": "pt", "Q652": "it", "Q1860": "en", "Q150": "fr", "Q188": "de",
           "Q1321": "es", "Q5287": "ja", "Q7737": "ru"}
PREFERENCIA = ["pt-br", "pt", "it", "en"]


def baixar(url, dados=None, tentativas=3):
    corpo = urllib.parse.urlencode(dados).encode() if dados else None
    for n in range(tentativas):
        try:
            pedido = urllib.request.Request(url, data=corpo, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(pedido, timeout=90) as r:
                return json.loads(r.read())
        except (OSError, http.client.HTTPException, ValueError) as e:
            erro = e
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404):
                break
            # 429 = consultas demais; o serviço diz quanto esperar
            espera = str(getattr(e, "headers", None) and e.headers.get("Retry-After") or "")
            time.sleep(min(int(espera), 120) if espera.isdigit() else 5 * (n + 1))
    raise RuntimeError(f"{url[:120]}: {erro}")


def candidatos(buscar):
    """{Q...: {"ia": [...], "v": [...], "n": artigos}}, os mais conhecidos primeiro."""
    filmes = {}
    for tipo in TIPOS:
        for condicao in LIVRES:
            for chave, prop in FONTES.items():
                try:
                    r = buscar("https://query.wikidata.org/sparql", {"query": CONSULTA % (tipo, prop, condicao), "format": "json"})
                except RuntimeError as e:
                    print("aviso:", tipo, prop, e)  # os outros tipos continuam valendo
                    continue
                linhas = r["results"]["bindings"]
                print(tipo, prop, condicao[:16], len(linhas))
                for linha in linhas:
                    q = linha["f"]["value"].rsplit("/", 1)[-1]
                    f = filmes.setdefault(q, {"ia": [], "v": [], "n": int(linha["n"]["value"])})
                    # O vídeo vem como endereço (.../Special:FilePath/Nome%20do%20filme.webm).
                    valor = urllib.parse.unquote(linha["x"]["value"].rsplit("/Special:FilePath/", 1)[-1])
                    if valor not in f[chave]:
                        f[chave].append(valor)
    return dict(sorted(filmes.items(), key=lambda kv: -kv[1]["n"]))


def entidades(ids, buscar, props):
    """Fichas do Wikidata, 50 por vez (o limite da API)."""
    fichas = {}
    for i in range(0, len(ids), 50):
        r = buscar("https://www.wikidata.org/w/api.php", {
            "action": "wbgetentities", "format": "json", "ids": "|".join(ids[i:i + 50]),
            "props": props, "languages": "|".join(PREFERENCIA)})
        fichas.update(r.get("entities", {}))
        time.sleep(0.3)
    return fichas


def texto(ficha, campo):
    valores = ficha.get(campo) or {}
    return next((valores[i]["value"] for i in PREFERENCIA if i in valores), None)


def valores(ficha, prop):
    """Valores de uma propriedade: os preferidos, se houver; senão todos os que não foram descartados."""
    lista = [c for c in ficha.get("claims", {}).get(prop, []) if c.get("rank") != "deprecated"]
    lista = [c for c in lista if c.get("rank") == "preferred"] or lista
    return [c["mainsnak"]["datavalue"]["value"] for c in lista if c.get("mainsnak", {}).get("datavalue")]


def ids_de(ficha, prop):
    return [v["id"] for v in valores(ficha, prop) if isinstance(v, dict) and "id" in v]


def ano(ficha):
    anos = [int(m[1]) for v in valores(ficha, "P577") if (m := re.match(r"\+(\d{4})", v.get("time", "")))]
    return min(anos) if anos else None


def minutos(ficha):
    for v in valores(ficha, "P2047"):
        n = float(v["amount"])
        return round(n / 60) if v.get("unit", "").endswith("/Q11574") else round(n)
    return None


def video_ia(ident, buscar):
    """(url, minutos) do melhor MP4 do item: H.264 primeiro, porque toda TV toca."""
    ficha = buscar("https://archive.org/metadata/" + urllib.parse.quote(ident), None)
    if ficha.get("is_dark") or ficha.get("nodownload"):
        return None
    ordem = {"h.264": 0, "h.264 ia": 1, "mpeg4": 2, "512kb mpeg4": 3}

    def duracao(a):
        t = str(a.get("length") or "0")
        try:
            return sum(float(p) * 60 ** i for i, p in enumerate(reversed(t.split(":"))))
        except ValueError:
            return 0.0

    mp4 = [a for a in ficha.get("files", []) if a.get("name", "").lower().endswith(".mp4") and not a.get("private")]
    if not mp4:
        return None
    maior = max(duracao(a) for a in mp4)
    # Item com vários vídeos (extras, trailers): só valem os que têm a duração do filme.
    mp4 = [a for a in mp4 if duracao(a) >= maior * 0.9]
    a = min(mp4, key=lambda x: ordem.get(x.get("format", "").lower(), 9))
    return f"https://archive.org/download/{urllib.parse.quote(ident)}/{urllib.parse.quote(a['name'])}", round(maior / 60) or None


def video_commons(arquivo, buscar):
    """(url, minutos) da versão até 720p; o original costuma ser pesado demais pra uma TV simples."""
    r = buscar("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "format": "json", "titles": "File:" + arquivo,
        "prop": "videoinfo", "viprop": "derivatives|url|size"})
    pagina = next(iter(r.get("query", {}).get("pages", {}).values()), {})
    info = (pagina.get("videoinfo") or [None])[0]
    if not info:
        return None
    versoes = [d for d in info.get("derivatives", []) if 240 <= int(d.get("height") or 0) <= 720 and "webm" in d.get("type", "")]
    url = max(versoes, key=lambda d: int(d["height"]))["src"] if versoes else info.get("url")
    return (url, round(float(info.get("duration") or 0) / 60) or None) if url else None


def achar_video(dados, buscar):
    for funcao, lista in ((video_ia, dados["ia"]), (video_commons, dados["v"])):
        for item in lista[:2]:
            try:
                if achado := funcao(item, buscar):
                    return achado
            except (RuntimeError, KeyError, TypeError, ValueError) as e:
                print("aviso:", e)
    return None


def poster(ficha):
    for prop in ("P3383", "P18"):
        for nome in valores(ficha, prop):
            if isinstance(nome, str):
                return "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(nome.replace(" ", "_")) + "?width=330"
    return None


def gerar(buscar=baixar, maximo=MAX_FILMES):
    livres = candidatos(buscar)
    print(len(livres), "filmes livres com vídeo no Wikidata")
    ids = list(livres)[:maximo + maximo // 4]  # sobra pros que não tiverem vídeo que preste
    fichas = entidades(ids, buscar, "labels|descriptions|claims")
    apoio = sorted({x for f in fichas.values() for p in ("P136", "P57") for x in ids_de(f, p)})
    nomes = {q: texto(f, "labels") for q, f in entidades(apoio, buscar, "labels").items()}
    with ThreadPoolExecutor(4) as grupo:
        videos = dict(zip(ids, grupo.map(lambda q: achar_video(livres[q], buscar), ids)))

    filmes = []
    for q in ids:
        ficha, video = fichas.get(q, {}), videos.get(q)
        titulo = texto(ficha, "labels")
        if not video or not titulo:
            continue
        original = next((v["text"] for v in valores(ficha, "P1476") if isinstance(v, dict) and "text" in v), None)
        f = {
            "id": q, "t": titulo, "o": original if original != titulo else None, "a": ano(ficha),
            "d": minutos(ficha) or video[1],
            "g": [nomes[g] for g in ids_de(ficha, "P136") if nomes.get(g)][:4],
            "l": "mudo" if "Q226730" in ids_de(ficha, "P31") + ids_de(ficha, "P136")
            else next((IDIOMAS[i] for i in ids_de(ficha, "P364") if i in IDIOMAS), None),
            "s": texto(ficha, "descriptions"),
            "r": ", ".join(nomes[d] for d in ids_de(ficha, "P57") if nomes.get(d)) or None,
            "p": poster(ficha), "u": video[0],
        }
        if f["d"] is not None and f["d"] < DURACAO_MINIMA:
            continue
        if video[1] and video[1] < f["d"] * 0.6:
            continue  # trailer ou trecho no lugar do filme
        filmes.append({k: v for k, v in f.items() if v not in (None, [], "")})
    return {"gerado": int(time.time()), "filmes": filmes[:maximo]}


if __name__ == "__main__":
    catalogo = gerar()
    if len(catalogo["filmes"]) < 50:
        sys.exit("poucos filmes: alguma fonte falhou, não publica")
    with open(sys.argv[1], "w", encoding="utf-8") as saida:
        json.dump(catalogo, saida, ensure_ascii=False, separators=(",", ":"))
    print(len(catalogo["filmes"]), "filmes publicados")
    for x in catalogo["filmes"][:30]:
        print(x.get("a"), x["t"], x.get("d"), x.get("l"), x["u"].split("/")[2])
