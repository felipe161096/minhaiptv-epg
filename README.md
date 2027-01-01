# minhaiptv-epg

Gera duas vezes por dia o guia de programação (EPG) usado pelo app **Minha IPTV** e
publica um `epg.json` no branch `dados`. O app baixa no máximo a cada 6 h.

- Fontes: grabber do [iptv-org/epg](https://github.com/iptv-org/epg): mi.tv e meuguia.tv
  (Brasil); RaiPlay, Mediaset, Sky e SuperGuidaTV (Itália); RTP, MEO e TVI (Portugal);
  Pluto TV (Brasil e Itália).
- `scripts/montar_canais.py`: escolhe uma fonte por canal.
- `scripts/converter.py`: XMLTV -> JSON curto, de 1 h atrás até 44 h à frente, com a imagem do
  programa quando a fonte informa.
- `scripts/jogos.py`: agenda de futebol (séries A e B, estaduais, Itália e copas) -> `jogos.json`, da
  TheSportsDB. Uma consulta a cada 2,5 s, pra respeitar o limite da chave grátis.
- `scripts/filmes.py`: filmes livres, com vídeo no Wikimedia Commons ou no Internet Archive ->
  `filmes.json`. Uma vez por semana, branch `filmes`. Os critérios estão no começo do script.
  Junto saem `filmes-it.json` (textos em italiano) e `adultos.json` (só títulos conferidos à mão).
- `scripts/brasileiros.json`: filmes brasileiros de até 1955, conferidos à mão. Para incluir outro,
  basta uma linha com o nome do item no Internet Archive, o título e o ano.
- `.github/workflows/jogos.yml`: roda `jogos.py` 6 vezes por dia e publica no branch `jogos`.
- `.github/workflows/epg.yml`: agendamento e botão "Run workflow".

Por que duas vezes e 44 h: em 2026-12-24 o GitHub rodou com 7 h de atraso, e o guia de 30 h
acabava às 19h da Itália. Com a folga atual, uma rodada pode atrasar ou falhar.

Branches: `dados` (guia), `jogos` (agenda), `filmes` e `apk` (versões do app, publicadas por `tools/publicar.sh` no projeto
do app). Todos têm sempre um commit só, sobrescrito, então o repositório não cresce. Se o
GitHub pausar o agendamento por inatividade, reative em Actions.
