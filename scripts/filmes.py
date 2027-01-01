#!/usr/bin/env python3
"""Filmes que podem ser vistos de graça, dentro da lei -> filmes.json, pro app Minha IPTV.

De onde vêm:
- Wikimedia Commons: todo filme com vídeo lá, porque o Commons só aceita obra livre e confere a licença.
- Internet Archive: só se o Wikidata, revisado pela comunidade, disser que o filme é domínio público
  (P6216) ou Creative Commons (P275), e ele for dos Estados Unidos ou de até 1930. A licença escrita lá
  NÃO serve: quem preenche é quem enviou o arquivo, e "Sabrina" (1954) aparece como livre.
- Filme europeu no Internet Archive: se diretor, roteirista e compositor morreram há mais de 70 anos, que
  é o prazo da União Europeia (Diretiva 2006/116/CE, art. 2). Sem a data de algum deles, não entra.
- brasileiros.json: filmes brasileiros no Internet Archive, escolhidos à mão. No Brasil, o filme fica
  livre 70 anos depois de divulgado (Lei 9.610, art. 44); o script confere o ano a cada rodada.
"Domínio público" costuma ser o dos Estados Unidos; em outros países o prazo pode ser outro.

Formato: {"v": versão, "gerado": seg, "filmes": [{"id": "Q...", "t": título, "o": título original, "a": ano,
"d": minutos, "g": [gêneros], "l": idioma, "b": bandeira, "s": resumo, "r": direção, "p": pôster, "u": vídeo}, ...]}
Primeiro os brasileiros, depois os longas falados, depois os mudos, por fim os curtas; em cada grupo, os mais conhecidos
primeiro (número de Wikipédias que têm artigo sobre o filme). Resumos: Wikipédia em português (CC BY-SA).
Saem mais dois arquivos ao lado dele: filmes-it.json ({"Q...": {"t", "s", "g"}}, pro app em italiano) e
adultos.json (mesmo formato do filmes.json, só os de ADULTOS; no app, fica atrás da senha).
Uso: filmes.py filmes.json
"""
import http.client
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "MinhaIPTV-filmes/1.0 (https://github.com/felipe161096/minhaiptv-epg)"
VERSAO = 3  # o app ignora catálogo mais antigo: os dois primeiros tinham filme que não podia estar lá
LIMITES = (900, 350, 250)  # longas falados, longas mudos, curtas
DURACAO_MINIMA = 4  # minutos; menos que isso é registro ou trecho
MINUTOS_LONGA = 40
BITS_POR_SEG = 3_000_000  # acima disso pesa demais pra uma TV simples e pra internet do celular
ADULTO = ("pornogr", "porn film", "erótic", "erotic", "sexploitation")  # fora do catálogo da família
# Conferidos à mão, um por um: elenco adulto e vídeo no Commons. Nada entra aqui automaticamente.
ADULTOS = {"Q579826", "Q135284", "Q3391077", "Q3847942", "Q6749434"}
# Nunca, em lugar nenhum: nudez de menor de idade (Child Bride, 1938; Êxtase, 1933) e racismo (Ingagi, 1930).
PROIBIDOS = {"Q5097709", "Q369346", "Q6031806"}

# filme, longa, curta, animação, longa animado, curta animado, documentário, mudo, telefilme
TIPOS = ["Q11424", "Q24869", "Q24862", "Q202866", "Q29168811", "Q17517379", "Q93204", "Q226730", "Q506240"]
# CC BY 4.0/3.0, CC BY-SA 4.0/3.0, CC0
LICENCAS = "wd:Q20007257 wd:Q14947546 wd:Q18199165 wd:Q14946043 wd:Q6938433"
# Uma consulta por tipo, licença e fonte: numa só, passava dos 60 s que o Wikidata permite, e ele
# corta a resposta no meio (chega um JSON quebrado, sem código de erro).
CONSULTA = "SELECT ?f ?x ?n WHERE { ?f wdt:P31 wd:%s ; wdt:%s ?x . %s ?f wikibase:sitelinks ?n . }"
DOMINIO_PUBLICO = "?f wdt:P6216 wd:Q19652 ."
CC_NO_WIKIDATA = "VALUES ?lic { %s } ?f wdt:P275 ?lic ." % LICENCAS
# (chave, propriedade, condição): vídeo no Commons; Internet Archive só com a licença no Wikidata
EUROPEU = "VALUES ?pais { wd:Q45 wd:Q38 wd:Q172579 wd:Q29 wd:Q142 wd:Q183 } ?f wdt:P495 ?pais ."
FONTES = [("v", "P10", ""), ("ia", "P724", DOMINIO_PUBLICO), ("ia", "P724", CC_NO_WIKIDATA), ("eu", "P724", EUROPEU)]

IDIOMAS = {"Q5146": "pt", "Q750553": "pt", "Q652": "it", "Q1860": "en", "Q150": "fr", "Q188": "de",
           "Q1321": "es", "Q5287": "ja", "Q7737": "ru"}
# País de origem -> bandeira (os países antigos usam a do atual; a União Soviética não tem)
PAISES = {"Q155": "BR", "Q38": "IT", "Q172579": "IT", "Q45": "PT", "Q30": "US", "Q142": "FR", "Q183": "DE", "Q41304": "DE",
          "Q43287": "DE", "Q7318": "DE", "Q145": "GB", "Q174193": "GB", "Q29": "ES", "Q17": "JP", "Q159": "RU", "Q16": "CA",
          "Q408": "AU", "Q96": "MX", "Q414": "AR", "Q668": "IN", "Q148": "CN", "Q35": "DK", "Q34": "SE", "Q20": "NO",
          "Q33": "FI", "Q40": "AT", "Q31": "BE", "Q55": "NL", "Q36": "PL", "Q213": "CZ", "Q28": "HU", "Q39": "CH"}
PREFERENCIA = ["pt-br", "pt", "it", "en", "mul"]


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
    """{Q...: {"ia": [...], "v": [...], "cc": Creative Commons, "n": artigos}}, os mais conhecidos primeiro."""
    filmes = {}
    for tipo in TIPOS:
        for chave, prop, condicao in FONTES:
            try:
                r = buscar("https://query.wikidata.org/sparql", {"query": CONSULTA % (tipo, prop, condicao), "format": "json"})
            except RuntimeError as e:
                print("aviso:", tipo, prop, e)  # os outros tipos continuam valendo
                continue
            linhas = r["results"]["bindings"]
            print(tipo, prop, condicao[:16] or "Commons", len(linhas))
            for linha in linhas:
                q = linha["f"]["value"].rsplit("/", 1)[-1]
                f = filmes.setdefault(q, {"ia": [], "v": [], "eu": [], "cc": False, "n": int(linha["n"]["value"])})
                f["cc"] = f["cc"] or condicao == CC_NO_WIKIDATA
                # O vídeo vem como endereço (.../Special:FilePath/Nome%20do%20filme.webm).
                valor = urllib.parse.unquote(linha["x"]["value"].rsplit("/Special:FilePath/", 1)[-1])
                if valor not in f[chave]:
                    f[chave].append(valor)
    return {q: f for q, f in sorted(filmes.items(), key=lambda kv: -kv[1]["n"]) if q not in PROIBIDOS}


def entidades(ids, buscar, props):
    """Fichas do Wikidata, 50 por vez (o limite da API)."""
    fichas = {}
    for i in range(0, len(ids), 50):
        r = buscar("https://www.wikidata.org/w/api.php", {
            "action": "wbgetentities", "format": "json", "ids": "|".join(ids[i:i + 50]),
            "props": props, "languages": "|".join(PREFERENCIA), "sitefilter": "ptwiki|itwiki"})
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


def original(ficha):
    return next((v["text"] for v in valores(ficha, "P1476") if isinstance(v, dict) and "text" in v), None)


def titulo(ficha):
    """Título em português (do artigo ou do rótulo); senão o original, se a pessoa consegue ler."""
    rotulos, nome_original = ficha.get("labels") or {}, original(ficha)
    nomes = [ficha.get("sitelinks", {}).get("ptwiki", {}).get("title")] + [rotulos.get(i, {}).get("value") for i in ("pt-br", "pt")]
    nomes = [re.sub(r"\s*\([^)]*\)$", "", n) or n for n in nomes if n]
    if nomes:
        # Artigo com o título original ("Charade") e rótulo traduzido ("Charada"): vale o traduzido.
        return next((n for n in nomes if n != nome_original), nomes[0])
    if nome_original and re.match(r"[ -\u024F]+$", nome_original):
        return nome_original
    return texto(ficha, "labels")


TITULO_NO_BRASIL = re.compile(
    r"\((?:[^()]*?[;/,]\s*)?(?:no )?(?:prt?/)?(?:brasil|bra|br)\b\.?(?:\s*/\s*(?:portugal|prt|pt)\b\.?)?\s*[:,]?\s*"
    r"([^;/()]+?)\s*(?:[;/)]|,? ou |,? prt\b|,? pt\b|,? em portugal)", re.I)


def titulo_no_brasil(resumo):
    """"His Girl Friday (bra: Jejum de Amor; prt: ...) é um filme" -> "Jejum de Amor"."""
    m = TITULO_NO_BRASIL.search((resumo or "")[:260])
    nome = m[1].strip(" \"“”'’:,.") if m else ""
    return nome if 1 < len(nome) <= 60 and not re.match(r"(prt?|pt|no|em|portugal)\b", nome, re.I) else None


def generos(ficha, nomes, idioma="pt"):
    """"Filme sobre crimes" -> "crimes"; "filme mudo" sai, porque o idioma já diz."""
    saida = []
    if idioma == "it":
        nomes = {g: re.sub(r"^(film|cinema) (di|sui|sul|d')\s*", "", n or "") for g, n in nomes.items()}
    for g in ids_de(ficha, "P136"):
        nome = (nomes.get(g) or "").lower().replace("comédia cinematográfica", "comédia").replace("cinema western", "faroeste")
        nome = re.sub(r"^(filme|cinema) (de|sobre) ", "", nome)
        if nome and nome not in ("filme mudo", "curta-metragem", "film muto", "cortometraggio") and nome not in saida:
            saida.append(nome)
    return saida[:4]


def cortar(t, limite=320):
    return t if len(t) <= limite else t[:limite].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def artigos(titulos, buscar, idioma="pt"):
    """{título pedido: começo do artigo na Wikipédia}, 20 por consulta (o limite da API)."""
    saida = {}
    for i in range(0, len(titulos), 20):
        lote = titulos[i:i + 20]
        try:
            r = buscar(f"https://{idioma}.wikipedia.org/w/api.php", {
                "action": "query", "format": "json", "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": 20,
                "redirects": 1, "titles": "|".join(lote)}).get("query", {})
        except RuntimeError as e:
            print("aviso:", e)
            continue
        muda = {x["from"]: x["to"] for x in r.get("normalized", []) + r.get("redirects", [])}
        textos = {p.get("title"): " ".join((p.get("extract") or "").split()) for p in r.get("pages", {}).values()}
        for pedido in lote:
            final = muda.get(pedido, pedido)
            if t := textos.get(muda.get(final, final)):
                saida[pedido] = t
        time.sleep(0.3)
    return saida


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


def ano_errado(nome, ano_do_filme):
    """O nome do arquivo tem um ano, e nenhum é o do filme: é outro filme com título parecido."""
    anos = [int(a) for a in re.findall(r"(?<!\d)(18[89]\d|19\d\d)(?![\dxp])", nome)]  # de 2000 em diante costuma ser a data do envio
    return bool(anos and ano_do_filme) and all(abs(a - ano_do_filme) > 5 for a in anos)


def video_ia(ident, ano_do_filme, buscar):
    """(url, minutos) do MP4 do item: o melhor que não pese demais, H.264 primeiro, porque toda TV toca."""
    ficha = buscar("https://archive.org/metadata/" + urllib.parse.quote(ident), None)
    if ficha.get("is_dark") or ficha.get("nodownload"):
        return None

    def duracao(a):
        t = str(a.get("length") or "0")
        try:
            return sum(float(p) * 60 ** i for i, p in enumerate(reversed(t.split(":"))))
        except ValueError:
            return 0.0

    def ordem(a):
        bits = int(a.get("size") or 0) * 8 / max(duracao(a), 1)
        pesado = bits > BITS_POR_SEG
        return not a.get("format", "").lower().startswith("h.264"), pesado, bits if pesado else -bits

    mp4 = [a for a in ficha.get("files", []) if a.get("name", "").lower().endswith(".mp4") and not a.get("private")
           and not ano_errado(a["name"], ano_do_filme)]
    if not mp4:
        return None
    maior = max(duracao(a) for a in mp4)
    # Item com vários vídeos (extras, trailers): só valem os que têm a duração do filme.
    a = min((a for a in mp4 if duracao(a) >= maior * 0.9), key=ordem)
    return f"https://archive.org/download/{urllib.parse.quote(ident)}/{urllib.parse.quote(a['name'])}", round(maior / 60) or None


def video_commons(arquivo, _ano, buscar):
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


def livre_no_brasil_ate():
    return time.gmtime().tm_year - 71


def autores(ficha):
    """Quem a lei europeia conta: direção, roteiro e diálogos, música. None = o Wikidata não diz quem são."""
    direcao, roteiro = ids_de(ficha, "P57"), ids_de(ficha, "P58")
    return direcao + roteiro + ids_de(ficha, "P86") if direcao and roteiro else None


def livre_na_europa(ficha, mortes):
    """Livre a partir de 1º de janeiro do 71º ano depois da última morte."""
    pessoas = autores(ficha)
    return bool(pessoas) and all(mortes.get(p) and mortes[p] <= time.gmtime().tm_year - 71 for p in pessoas)


def ano_da_morte(ficha):
    anos = [int(m[1]) for v in valores(ficha, "P570") if isinstance(v, dict) and (m := re.match(r"\+(\d{4})", v.get("time", "")))]
    return max(anos) if anos else None


def achar_video(dados, ficha, buscar, mortes):
    """O primeiro vídeo que serve, do Commons (licença conferida) ou do Internet Archive."""
    fontes = [(video_commons, dados["v"])]
    ano_do_filme, paises = ano(ficha), ids_de(ficha, "P495")
    livre_ate = livre_no_brasil_ate() if "Q155" in paises else 1930
    if dados["cc"] or "Q30" in paises or (ano_do_filme and ano_do_filme <= livre_ate):
        fontes.append((video_ia, dados["ia"]))
    if dados["eu"] and livre_na_europa(ficha, mortes):
        fontes.append((video_ia, dados["eu"]))
    esperado = minutos(ficha)
    for funcao, lista in fontes:
        for item in lista[:3]:
            try:
                achado = funcao(item, ano_do_filme, buscar)
            except (RuntimeError, KeyError, TypeError, ValueError) as e:
                print("aviso:", e)
                continue
            # Bem mais curto que o filme: é trailer ou trecho. Sem duração pra comparar, só longa ou mudo.
            minimo = esperado * 0.6 if esperado else 0 if mudo(ficha) else MINUTOS_LONGA
            if achado and (achado[1] or 0) >= minimo:
                return achado
    return None


def emoji(sigla):
    return "".join(chr(0x1F1E6 + ord(letra) - ord("A")) for letra in sigla)


def bandeira(ficha):
    sigla = next((PAISES[p] for p in ids_de(ficha, "P495") if p in PAISES), None)
    return emoji(sigla) if sigla else None


def poster(ficha):
    for prop in ("P3383", "P18"):
        for nome in valores(ficha, prop):
            if isinstance(nome, str):
                return "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(nome.replace(" ", "_")) + "?width=330"
    return None


def sem_acento(t):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", t).lower())


def brasileiros(buscar):
    """Os de brasileiros.json que já são livres e têm vídeo: os falados mais novos primeiro."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "brasileiros.json"), encoding="utf-8") as f:
        lista = [x for x in json.load(f) if x.get("cc") or x["a"] <= livre_no_brasil_ate()]
    nomes = {x["ia"]: [f"{x['t']} (filme)", f"{x['t']} (filme de {x['a']})", f"{x['t']} ({x['a']})", x["t"]] for x in lista}
    textos = artigos([n for v in nomes.values() for n in v], buscar)
    saida = []
    for x in sorted(lista, key=lambda x: (x.get("l") == "mudo", -x["a"])):
        try:
            video = video_ia(x["ia"], None if x.get("cc") else x["a"], buscar)
        except (RuntimeError, KeyError, TypeError, ValueError) as e:
            print("aviso:", e)
            continue
        if not video or (video[1] or 0) < DURACAO_MINIMA:
            print("sem vídeo:", x["t"])
            continue
        # O artigo tem que ser deste filme, não de uma música ou de outro com o mesmo nome.
        resumo = next((t for n in nomes[x["ia"]] if (t := textos.get(n)) and re.search("filme|cinema|document", t)
                       and any(str(x["a"] + d) in t for d in (-1, 0, 1))), None)
        f = {"id": "ia-" + x["ia"], "t": x["t"], "o": x.get("o"), "a": x["a"], "d": video[1], "g": x["g"], "l": x.get("l", "pt"),
             "b": emoji(x.get("b", "BR")), "s": cortar(resumo) if resumo else None, "r": x.get("r"),
             "p": "https://archive.org/services/img/" + urllib.parse.quote(x["ia"]), "u": video[0]}
        saida.append({k: v for k, v in f.items() if v})
    print(len(saida), "brasileiros")
    return saida


def mudo(ficha):
    return "Q226730" in ids_de(ficha, "P31") + ids_de(ficha, "P136")


def escolher(livres, fichas, nomes):
    """Ids em ordem de exibição: longas falados, longas mudos e curtas, cada grupo até o seu limite."""
    grupos = ([], [], [])
    for q in livres:  # já vem dos mais conhecidos pros menos
        ficha = fichas.get(q, {})
        if not titulo(ficha) or q in ADULTOS or any(parte in (nomes.get(g) or "").lower() for g in ids_de(ficha, "P136") for parte in ADULTO):
            continue
        # Propaganda nazista tem no Commons, por interesse histórico; aqui não.
        if any("propaganda" in (nomes.get(g) or "").lower() for g in ids_de(ficha, "P136")) and \
                bandeira(ficha) == emoji("DE") and 1933 <= (ano(ficha) or 0) <= 1945:
            continue
        d = minutos(ficha)
        grupos[2 if d is not None and d < MINUTOS_LONGA else 1 if mudo(ficha) else 0].append(q)
    print("longas falados, longas mudos, curtas:", [len(g) for g in grupos])
    de_casa = {emoji(p) for p in ("BR", "PT", "IT")}  # esses entram todos
    return [q for grupo, limite in zip(grupos, LIMITES) for i, q in enumerate(grupo) if i < limite or bandeira(fichas[q]) in de_casa]


def montar(q, ficha, video, resumo, nomes):
    nome = titulo_no_brasil(resumo) or titulo(ficha)
    f = {
        "id": q, "t": nome, "o": original(ficha) if original(ficha) != nome else None, "a": ano(ficha),
        "d": minutos(ficha) or video[1], "g": generos(ficha, nomes),
        "l": "mudo" if mudo(ficha) else next((IDIOMAS[i] for i in ids_de(ficha, "P364") if i in IDIOMAS), None),
        "b": bandeira(ficha), "s": cortar(resumo) if resumo else None,
        "r": ", ".join(nomes[d] for d in ids_de(ficha, "P57") if nomes.get(d)) or None,
        "p": poster(ficha), "u": video[0],
    }
    return {k: v for k, v in f.items() if v not in (None, [], "")}


def em_italiano(ids, fichas, nomes_it, buscar):
    """{Q...: título, resumo e gêneros em italiano}, só o que existir."""
    artigo = {q: fichas[q].get("sitelinks", {}).get("itwiki", {}).get("title") for q in ids}
    textos = artigos([t for t in artigo.values() if t], buscar, "it")
    saida = {}
    for q in ids:
        rotulo = (fichas[q].get("labels") or {}).get("it", {}).get("value")
        nome, resumo = artigo[q] or rotulo, textos.get(artigo[q])
        f = {"t": re.sub(r"\s*\([^)]*\)$", "", nome) or nome if nome else None, "s": cortar(resumo) if resumo else None,
             "g": generos(fichas[q], nomes_it, "it")}
        saida[q] = {k: v for k, v in f.items() if v}
    return {q: f for q, f in saida.items() if f}


def gerar(buscar=baixar):
    """(catálogo, textos em italiano, catálogo adulto)"""
    livres = candidatos(buscar)
    print(len(livres), "filmes candidatos no Wikidata")
    fichas = entidades(list(livres), buscar, "labels|claims|sitelinks")
    apoio = sorted({x for f in fichas.values() for p in ("P136", "P57") for x in ids_de(f, p)})
    rotulos = entidades(apoio, buscar, "labels")
    nomes = {q: texto(f, "labels") for q, f in rotulos.items()}
    nomes_it = {q: (f.get("labels") or {}).get("it", {}).get("value") for q, f in rotulos.items()}
    europeus = [q for q in livres if livres[q]["eu"] and q in fichas and (ano(fichas[q]) or 9999) <= time.gmtime().tm_year - 71]
    pessoas = sorted({p for q in europeus for p in autores(fichas[q]) or []})
    mortes = {p: ano_da_morte(f) for p, f in entidades(pessoas, buscar, "claims").items()}
    print(len(europeus), "europeus antigos;", sum(livre_na_europa(fichas[q], mortes) for q in europeus), "com todos os autores mortos há 70 anos")

    ids = escolher(livres, fichas, nomes)
    adultos = [q for q in livres if q in ADULTOS and q in fichas]
    artigo = {q: fichas[q].get("sitelinks", {}).get("ptwiki", {}).get("title") for q in ids + adultos}
    textos = artigos([t for t in artigo.values() if t], buscar)
    with ThreadPoolExecutor(4) as grupo:
        videos = dict(zip(ids + adultos, grupo.map(lambda q: achar_video(livres[q], fichas[q], buscar, mortes), ids + adultos)))

    def lista(quais):
        filmes = [montar(q, fichas[q], videos[q], textos.get(artigo[q]), nomes) for q in quais if videos.get(q)]
        return [f for f in filmes if f.get("d", 0) >= DURACAO_MINIMA]

    def catalogo(filmes):
        return {"v": VERSAO, "gerado": int(time.time()), "filmes": filmes}

    nossos = brasileiros(buscar)
    repetidos = {(sem_acento(f["t"]), f["a"]) for f in nossos}
    outros = [f for f in lista(ids) if not any((sem_acento(f["t"]), f.get("a", 0) + n) in repetidos for n in (-1, 0, 1))]
    italiano = em_italiano([f["id"] for f in outros], fichas, nomes_it, buscar)
    return catalogo(nossos + outros), italiano, catalogo(lista(adultos))


if __name__ == "__main__":
    catalogo, italiano, adulto = gerar()
    if len(catalogo["filmes"]) < 50:
        sys.exit("poucos filmes: alguma fonte falhou, não publica")
    pasta = os.path.dirname(os.path.abspath(sys.argv[1]))
    for caminho, conteudo in ((sys.argv[1], catalogo), (os.path.join(pasta, "filmes-it.json"), italiano),
                              (os.path.join(pasta, "adultos.json"), adulto)):
        with open(caminho, "w", encoding="utf-8") as saida:
            json.dump(conteudo, saida, ensure_ascii=False, separators=(",", ":"))
    print(len(catalogo["filmes"]), "filmes,", len(italiano), "com texto em italiano,", len(adulto["filmes"]), "adultos")
    for x in [f for f in catalogo["filmes"] if f.get("b") in (emoji("PT"), emoji("IT"))]:
        print(x.get("a"), x["t"], x.get("d"), x.get("l"), x["u"].split("/")[2])
