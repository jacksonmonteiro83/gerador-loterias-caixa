"""Testes offline do módulo de contingência por notícias, Google e Bing RSS."""

from __future__ import annotations

import json

import pytest

from src.etl import noticias
from src.utils import db

HTML_ACHE_MEGA = """
<html><head>
<meta name="description" content="Resultado da Mega-Sena de hoje, concurso 3099 (15/12/2026): 28, 30, 33, 43, 51, 57. 1 ganhador com 6 acertos: R$ 15.317.036,35. Próximo concurso (3100): sexta-feira, 01/01, às 21h, com prêmio estimado de R$ 1 bilhão; o resultado sai aqui logo após o sorteio.">
</head><body>
<table>
<tr><th>Concurso</th><th>Data</th><th>Números</th><th>Resultado</th></tr>
<tr><td>3098</td><td>13/12/2026</td><td>14 16 25 33 34 35</td><td>Acumulou</td></tr>
<tr><td>3097</td><td>10/12/2026</td><td>08 12 33 37 39 60</td><td>Acumulou</td></tr>
</table>
</body></html>
"""

HTML_ACHE_ESPECIAIS = {
    "dupla-sena": """
    <meta name="description" content="Resultado da Dupla Sena de hoje, concurso 3045 (16/12/2026): 23, 31, 35, 39, 41, 45. Ninguém acertou os 6 números do 1º sorteio: o prêmio acumulou. Próximo concurso (3046): sexta-feira, 18/12, às 21h.">
    <table><tr><td>3044</td><td>14/12/2026</td><td>1º 02 12 19 35 39 48 2º 05 19 22 35 43 44 1 ganhador</td></tr></table>
    """,
    "lotomania": """
    <meta name="description" content="Resultado da Lotomania de hoje, concurso 3012 (16/12/2026): 04, 07, 15, 17, 19, 27, 29, 31, 32, 39, 43, 44, 47, 48, 55, 63, 79, 86, 96, 99. Ninguém acertou.">
    <table><tr><td>3011</td><td>14/12/2026</td><td>00 03 07 13 14 18 34 42 43 49 53 54 57 60 64 87 92 93 95 96 Acumulou</td></tr></table>
    """,
    "super-sete": """
    <meta name="description" content="Resultado da Super Sete de hoje, concurso 935 (16/12/2026): 6, 8, 1, 0, 1, 9, 8. Ninguém acertou a faixa principal.">
    <table><tr><td>934</td><td>14/12/2026</td><td>0 3 8 0 0 8 4 Acumulou</td></tr></table>
    """,
}

HTML_JOVEM_PAN_QUINA = """
<p class="leading-relaxed">Concurso 7187, sorteado em 15/12/2026. Nenhuma aposta acertou a faixa principal, e o prêmio acumulou.</p>
<div>Quina CONCURSO 7187 | 15/12/2026 Acumulou 15 19 44 52 53</div>
"""

HTML_JOVEM_PAN_DUPLA = """
<p class="leading-relaxed">Concurso 3045, sorteado em 16/12/2026. Nenhuma aposta acertou a faixa principal, e o prêmio acumulou.</p>
<div>Dupla Sena CONCURSO 3045 | 16/12/2026 Acumulou 1º Sorteio 23 31 35 39 41 45 2º Sorteio 06 22 25 32 39 47</div>
"""

HTML_G1_QUINA = """
<html><body>
<h1>Quina hoje: resultado do concurso 7187 e números sorteados</h1>
<p>Estimativa do prêmio do próximo concurso, que será realizado na quarta-feira (16), é de R$ 17,5 milhões.</p>
<p>Veja abaixo os números do sorteio do concurso 7187 da Quina realizado nesta terça-feira (15): 15 - 19 - 44 - 52 - 53</p>
<p>Nenhuma aposta acertou os 5 números.</p>
</body></html>
"""

HTML_GZH_SUPERSETE = """
<html><body>
<h1>Super Sete 935 tem resultados divulgados; veja as dezenas</h1>
<p>Resultado da Super Sete 935, sorteada na cidade de São Paulo (SP), nesta quarta-feira (16):
coluna 1: 6 coluna 2: 8 coluna 3: 1 coluna 4: 0 coluna 5: 1 coluna 6: 9 coluna 7: 8
Premiação: 7 acertos: Não houve ganhador</p>
</body></html>
"""

XML_BING_RSS = """<?xml version="1.0" encoding="utf-8" ?>
<rss version="2.0"><channel>
  <item>
    <title>Quina 7189: veja os números sorteados hoje (17/12)</title>
    <link>https://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3a%2f%2fg1.globo.com%2floteria%2f7189.ghtml</link>
    <description>Confira os cinco números sorteados no concurso 7189 da Quina hoje (17/12/2026): 04 - 18 - 33 - 59 - 77. Prêmio acumulado.</description>
    <pubDate>Thu, 17 Dec 2026 22:10:00 GMT</pubDate>
  </item>
  <item>
    <title>Resultado da Quina 7189</title>
    <link>https://veja.abril.com.br/brasil/quina-7189/</link>
    <description>Os números sorteados foram informados pela Caixa.</description>
    <pubDate>Thu, 17 Dec 2026 22:15:00 GMT</pubDate>
  </item>
</channel></rss>
"""


def test_parse_acheconcursos_mega_sena_e_virada_de_ano():
    res = noticias.parse_acheconcursos("mega-sena", HTML_ACHE_MEGA, ano_referencia=2026)
    assert res["proximo"] == {"n": 3100, "d": "2027-01-01"}
    por_n = {r["concurso"]: r for r in res["registros"]}
    assert por_n[3099]["dezenas"] == [28, 30, 33, 43, 51, 57]
    assert por_n[3099]["data"] == "2026-12-15"
    assert por_n[3099]["premiacoes"][0]["numeroDeGanhadores"] == 1
    assert por_n[3098]["dezenas"] == [14, 16, 25, 33, 34, 35]
    assert por_n[3097]["dezenas"] == [8, 12, 33, 37, 39, 60]


def test_parse_acheconcursos_especiais():
    ds = noticias.parse_acheconcursos("dupla-sena", HTML_ACHE_ESPECIAIS["dupla-sena"], ano_referencia=2026)
    assert [r["concurso"] for r in ds["registros"]] == [3044, 3045]
    assert ds["registros"][0]["dezenas"] == [2, 12, 19, 35, 39, 48]  # só 1º sorteio
    assert ds["registros"][1]["dezenas"] == [23, 31, 35, 39, 41, 45]

    lm = noticias.parse_acheconcursos("lotomania", HTML_ACHE_ESPECIAIS["lotomania"], ano_referencia=2026)
    assert 100 in lm["registros"][0]["dezenas"]  # 00 -> 100
    assert 0 not in lm["registros"][0]["dezenas"]
    assert len(lm["registros"][0]["dezenas"]) == 20

    ss = noticias.parse_acheconcursos("super-sete", HTML_ACHE_ESPECIAIS["super-sete"], ano_referencia=2026)
    assert ss["registros"][0]["dezenas"] == [0, 3, 8, 0, 0, 8, 4]
    assert ss["registros"][1]["dezenas"] == [6, 8, 1, 0, 1, 9, 8]


def test_parse_jovempan():
    q = noticias.parse_jovempan("quina", HTML_JOVEM_PAN_QUINA)
    assert len(q) == 1
    assert q[0]["concurso"] == 7187
    assert q[0]["data"] == "2026-12-15"
    assert q[0]["dezenas"] == [15, 19, 44, 52, 53]

    ds = noticias.parse_jovempan("dupla-sena", HTML_JOVEM_PAN_DUPLA)
    assert ds[0]["concurso"] == 3045
    assert ds[0]["dezenas"] == [23, 31, 35, 39, 41, 45]


def test_extrair_de_texto_noticia_portais():
    g1 = noticias.extrair_de_texto_noticia("quina", HTML_G1_QUINA, concurso_esperado=7187, ano_referencia=2026)
    assert g1 is not None
    assert g1["dezenas"] == [15, 19, 44, 52, 53]

    ss = noticias.extrair_de_texto_noticia("super-sete", HTML_GZH_SUPERSETE, concurso_esperado=935, ano_referencia=2026)
    assert ss is not None
    assert ss["dezenas"] == [6, 8, 1, 0, 1, 9, 8]


def test_parse_rss_noticias_desembrulha_link_e_extrai_snippet():
    regs, urls = noticias.parse_rss_noticias("quina", XML_BING_RSS, concurso_esperado=7189, ano_referencia=2026)
    assert len(regs) == 1
    assert regs[0]["concurso"] == 7189
    assert regs[0]["data"] == "2026-12-17"
    assert regs[0]["dezenas"] == [4, 18, 33, 59, 77]
    assert urls == [
        "https://g1.globo.com/loteria/7189.ghtml",
        "https://veja.abril.com.br/brasil/quina-7189/",
    ]


def test_consolidar_candidatos_consenso_vs_divergencia():
    r_ok_1 = {"concurso": 7189, "data": "2026-12-17", "dezenas": [4, 18, 33, 59, 77], "premiacoes": None, "acumulado": None, "origem": "acheconcursos"}
    r_ok_2 = {"concurso": 7189, "data": None, "dezenas": [4, 18, 33, 59, 77], "premiacoes": None, "acumulado": None, "origem": "bing_rss:g1.globo.com"}
    r_ruim = {"concurso": 7189, "data": "2026-12-17", "dezenas": [1, 2, 3, 4, 5], "premiacoes": None, "acumulado": None, "origem": "outra"}

    # 2 x 1 -> consenso vence e preserva a data da fonte estruturada
    venc = noticias.consolidar_candidatos("quina", [("acheconcursos", r_ok_1), ("bing_rss:g1", r_ok_2), ("outra", r_ruim)])
    assert venc is not None
    assert venc["dezenas"] == [4, 18, 33, 59, 77]
    assert venc["data"] == "2026-12-17"

    # 1 x 1 -> empate divergente deve ser rejeitado
    empate = noticias.consolidar_candidatos("quina", [("acheconcursos", r_ok_1), ("jovempan", r_ruim)])
    assert empate is None


def test_complementar_atualizacao_mockada_recupera_atraso(tmp_path):
    caminho_db = tmp_path / "loterias.db"
    dir_hist = tmp_path / "historico"
    db.init_db(caminho_db)
    db.upsert_concursos(
        [
            {"loteria": "quina", "concurso": 7186, "data": "2026-12-14", "dezenas": [22, 23, 39, 41, 72]},
        ],
        caminho_db,
    )

    class Resp:
        def __init__(self, status_code: int, text: str = "", json_data=None):
            self.status_code = status_code
            self.text = text or (json.dumps(json_data) if json_data is not None else "")
            self._json = json_data

        def json(self):
            return self._json

    class Sessao:
        def get(self, url, **kwargs):
            if "herokuapp.com/api/quina/latest" in url:
                return Resp(200, json_data={
                    "concurso": 7188, "data": "16/12/2026",
                    "dezenas": ["01", "02", "14", "27", "50"],
                    "proximoConcurso": 7189, "dataProximoConcurso": "17/12/2026",
                })
            if "acheconcursos.com.br/loterias/quina" in url:
                return Resp(200, text="""
                <meta name="description" content="Resultado da Quina de hoje, concurso 7188 (16/12/2026): 01, 02, 14, 27, 50. Acumulou. Próximo concurso (7189): quinta-feira, 17/12.">
                <table><tr><td>7187</td><td>15/12/2026</td><td>15 19 44 52 53 Acumulou</td></tr></table>
                """)
            if "jovempan.com.br/loterias/quina/7187" in url:
                return Resp(200, text=HTML_JOVEM_PAN_QUINA)
            return Resp(404, "")

        def close(self):
            pass

    resultados = {
        k: {"loteria": k, "novos": 0, "ultimo": 1, "fonte": "caixa", "erro": None}
        for k in noticias.SORTEADAS
    }
    resultados["quina"] = {"loteria": "quina", "novos": 0, "ultimo": 7186, "fonte": "fallback", "erro": "HTTP 403"}

    rel = noticias.complementar_atualizacao(
        caminho_db, resultados, diretorio_historico=dir_hist, session=Sessao()
    )
    assert rel["quina"]["novos"] == 2
    assert resultados["quina"]["ultimo"] == 7188
    assert resultados["quina"]["fonte"] == "noticias"
    assert resultados["quina"]["erro"] is None
    assert db.ultimo_concurso("quina", caminho_db) == 7188
    proximos = noticias.carregar_proximos(dir_hist)
    assert proximos["quina"] == {"n": 7189, "d": "2026-12-17"}


def test_extrair_de_texto_noticia_nao_confunde_proximo_sorteio_7200():
    texto = (
        "Quina 7199 acumula e prêmio vai a R$ 11,1 milhões no próximo sorteio. "
        "O concurso Quina 7199, realizado no dia 30/12/2026 no Espaço da Sorte em São Paulo, acumulou mais uma vez. "
        "O resultado da Quina 7199 trouxe os números 10, 41, 58, 67 e 68. "
        "As Loterias Caixa realizarão o próximo sorteio da Quina, de número 7200, no dia 04/01/2027, "
        "com prêmio estimado em R$ 11,1 milhões para quem acertar as cinco dezenas."
    )
    assert noticias.extrair_de_texto_noticia("quina", texto, concurso_esperado=7200, ano_referencia=2026) is None
    reg = noticias.extrair_de_texto_noticia("quina", texto, concurso_esperado=7199, ano_referencia=2026)
    assert reg is not None
    assert reg["concurso"] == 7199
    assert reg["data"] == "2026-12-30"
    assert reg["dezenas"] == [10, 41, 58, 67, 68]


def test_buscar_contingencia_rejeita_duplicata_e_respeita_proximo_futuro():
    class Resp:
        def __init__(self, status_code: int, text: str = "", json_data=None):
            self.status_code = status_code
            self.text = text or (json.dumps(json_data) if json_data is not None else "")
            self._json = json_data

        def json(self):
            return self._json

    class SessaoFuturo:
        def __init__(self):
            self.urls = []

        def get(self, url, **kwargs):
            self.urls.append(url)
            if "acheconcursos.com.br/loterias/quina" in url:
                return Resp(200, text="""
                <meta name="description" content="Resultado da Quina de hoje, concurso 7199 (30/12/2026): 10, 41, 58, 67, 68. Acumulou. Próximo concurso (7200): segunda-feira, 04/01, às 21h.">
                """)
            return Resp(404, "")

        def close(self):
            pass

    s_fut = SessaoFuturo()
    res_fut = noticias.buscar_contingencia(
        "quina",
        7199,
        ultima_data="2026-12-30",
        session=s_fut,
        ultimas_dezenas=[10, 41, 58, 67, 68],
        proximo_conhecido={"n": 7200, "d": "2027-01-04"},
        agora="2027-01-01T12:00:00-03:00",
    )
    assert res_fut["registros"] == []
    assert res_fut["proximo"] == {"n": 7200, "d": "2027-01-04"}
    assert not any("/7200" in u or "7200" in u for u in s_fut.urls)

    class SessaoDuplicata:
        def get(self, url, **kwargs):
            if "herokuapp.com/api/quina/latest" in url:
                return Resp(200, json_data={
                    "concurso": 7200,
                    "data": "30/12/2026",
                    "dezenas": ["10", "41", "58", "67", "68"],
                })
            if "jovempan.com.br/loterias/quina/7200" in url:
                return Resp(200, text=(
                    "<div>Quina CONCURSO 7200 | 30/12/2026 Acumulou 10 41 58 67 68</div>"
                ))
            return Resp(404, "")

        def close(self):
            pass

    res_dup = noticias.buscar_contingencia(
        "quina",
        7199,
        ultima_data="2026-12-30",
        session=SessaoDuplicata(),
        ultimas_dezenas=[10, 41, 58, 67, 68],
        agora="2027-01-01T12:00:00-03:00",
    )
    assert res_dup["registros"] == []
