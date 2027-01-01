"""Contingência automática de resultados via portais de notícias, Google e Bing RSS.

Quando a API oficial da Caixa responde HTTP 403 e o espelho principal atrasa,
este módulo consulta fontes públicas alternativas (Ache Concursos, Jovem Pan,
Bing Notícias RSS, Google Notícias RSS e matérias de portais jornalísticos),
valida todas as dezenas contra as regras oficiais da modalidade e aplica
consenso entre fontes antes de persistir no histórico.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests

from ..core import calendario
from ..loterias.registry import get_loteria
from ..utils import db
from . import historico as historico_repo
from . import scraper
from .planilha import SORTEADAS
from .validacao import filtrar_validos, validar_historico

logger = logging.getLogger(__name__)

TIMEOUT = 12

HEADERS_HTML: dict[str, str] = {
    "User-Agent": scraper.USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
}

NOMES_BUSCA: dict[str, str] = {
    "mega-sena": "Mega-Sena",
    "lotofacil": "Lotofácil",
    "quina": "Quina",
    "lotomania": "Lotomania",
    "timemania": "Timemania",
    "dupla-sena": "Dupla Sena",
    "dia-de-sorte": "Dia de Sorte",
    "super-sete": "Super Sete",
}

SLUGS_ACHE: dict[str, str] = {
    "mega-sena": "mega-sena",
    "lotofacil": "lotofacil",
    "quina": "quina",
    "lotomania": "lotomania",
    "timemania": "timemania",
    "dupla-sena": "dupla-sena",
    "dia-de-sorte": "dia-de-sorte",
    "super-sete": "super-sete",
}

SLUGS_JP: dict[str, str] = dict(scraper.SLUGS)

DOMINIOS_CONFIAVEIS: tuple[str, ...] = (
    "g1.globo.com",
    "veja.abril.com.br",
    "infomoney.com.br",
    "gauchazh.clicrbs.com.br",
    "acheconcursos.com.br",
    "jovempan.com.br",
    "metropoles.com",
    "uol.com.br",
    "diariodonordeste.verdesmares.com.br",
)

FONTES_ESTRUTURADAS = frozenset({"acheconcursos", "jovempan", "herokuapp"})


def _limpar_html(texto: str) -> str:
    sem_scripts = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", texto, flags=re.S | re.I)
    sem_tags = re.sub(r"<[^>]+>", " ", sem_scripts)
    return re.sub(r"\s+", " ", html_lib.unescape(sem_tags)).strip()


def _parse_int_br(token: str) -> int:
    return int(token.replace(".", "").strip())


def _resolver_data_curta(dia: int, mes: int, ano_ref: int | None, data_ref: date | None = None) -> str | None:
    if ano_ref is None:
        ano_ref = calendario.agora_brasilia().date().year
    ano = int(ano_ref)
    if data_ref is not None and (mes, dia) < (data_ref.month, data_ref.day):
        ano += 1
    try:
        return date(ano, mes, dia).isoformat()
    except ValueError:
        return None


_MESES_PT: dict[str, int] = {
    "jan": 1, "janeiro": 1,
    "fev": 2, "fevereiro": 2,
    "mar": 3, "março": 3, "marco": 3,
    "abr": 4, "abril": 4,
    "mai": 5, "maio": 5,
    "jun": 6, "junho": 6,
    "jul": 7, "julho": 7,
    "ago": 8, "agosto": 8,
    "set": 9, "setembro": 9,
    "out": 10, "outubro": 10,
    "nov": 11, "novembro": 11,
    "dez": 12, "dezembro": 12,
}


def _extrair_data(texto: str, ano_referencia: int | None = None) -> str | None:
    m_full = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\b", texto)
    if m_full:
        dia, mes, ano = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        try:
            return date(ano, mes, dia).isoformat()
        except ValueError:
            return None
    m_ext = re.search(
        r"\b(\d{1,2})\s+(?:de\s+)?(janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\.?(?:\s+de)?\s+(20\d{2})\b",
        texto,
        re.I,
    )
    if m_ext:
        dia = int(m_ext.group(1))
        mes = _MESES_PT.get(m_ext.group(2).lower())
        ano = int(m_ext.group(3))
        if mes:
            try:
                return date(ano, mes, dia).isoformat()
            except ValueError:
                pass
    m_curta = re.search(r"\b(\d{2})/(\d{2})\b", texto)
    if m_curta:
        dia, mes = int(m_curta.group(1)), int(m_curta.group(2))
        return _resolver_data_curta(dia, mes, ano_referencia)
    return None


def _extrair_ganhadores(texto: str) -> list[dict] | None:
    if re.search(r"ningu[ée]m\s+acertou|nenhuma\s+aposta\s+acertou|n[ãa]o\s+houve\s+ganhadores?", texto, re.I):
        return [{"faixa": 1, "numeroDeGanhadores": 0}]
    if re.search(r"\buma\s+aposta\s+(?:acertou|ganhadora|levou|faturou)|aposta\s+[úu]nica\b", texto, re.I):
        return [{"faixa": 1, "numeroDeGanhadores": 1}]
    m = re.search(r"\b(\d+)\s+(?:aposta(?:s)?\s+)?ganhador(?:a|es)?\b", texto, re.I)
    if m:
        return [{"faixa": 1, "numeroDeGanhadores": int(m.group(1))}]
    m2 = re.search(r"\b(\d+)\s+apostas?\s+acertaram\s+(?:os\s+\d+|a\s+faixa\s+principal)", texto, re.I)
    if m2:
        return [{"faixa": 1, "numeroDeGanhadores": int(m2.group(1))}]
    if re.search(r"\bAcumulou\b", texto):
        return [{"faixa": 1, "numeroDeGanhadores": 0}]
    return None


def _normalizar_e_validar_dezenas(chave: str, brutas: list[int]) -> list[int] | None:
    spec = get_loteria(chave).spec
    esperado = SORTEADAS[chave]
    if len(brutas) != esperado:
        return None
    dezenas = scraper.normalizar_dezenas(chave, brutas)
    if chave != "super-sete":
        dezenas = sorted(dezenas)
    val = validar_historico(spec, [{"n": 1, "d": None, "z": dezenas}], sorteadas=esperado)
    if val["erros"]:
        return None
    return dezenas


def _mascarar_ruido(texto: str) -> str:
    limpo = re.sub(r"pr[óo]ximo\s+concurso\s*\(\d+\)[^.]*\.", " | ", texto, flags=re.I)
    limpo = re.sub(r"R\$\s*[\d.,]+(?:\s*(?:milh[õo]es|milh[ãa]o|bilh[õo]es|bilh[ãa]o|mil))?", " | ", limpo, flags=re.I)
    limpo = re.sub(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", " | ", limpo)
    limpo = re.sub(r"\b\d{1,2}h\d{0,2}(?:min)?\b", " | ", limpo, flags=re.I)
    limpo = re.sub(r"concurso\s*(?:n[º°o.]?\s*)?\d[\d.]*", " | ", limpo, flags=re.I)
    limpo = re.sub(
        r"\b\d+\s*(?:acertos?|ganhador(?:es|a)?|apostas?|milh[õo]es|milh[ãa]o|bilh[õo]es|mil|sorteio|dezenas|n[úu]meros)\b",
        " | ",
        limpo,
        flags=re.I,
    )
    limpo = re.sub(
        r"\b(?:segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo)(?:-feira)?\s*,?\s*\(?\d{1,2}\)?",
        " | ",
        limpo,
        flags=re.I,
    )
    return limpo


def _candidatos_sequencias(texto: str, k: int) -> list[list[int]]:
    resultados: list[list[int]] = []
    padrao = re.compile(
        r"(?:^|[\s:(\[|])((?:\d{1,3})(?:(?:\s*[-–—,;]\s*|\s+e\s+|\s+)\d{1,3})+)(?=$|[\s.,;:)\]|\n])",
        re.I,
    )
    for m in padrao.finditer(texto):
        nums = [int(x) for x in re.findall(r"\d{1,3}", m.group(1))]
        if len(nums) == k:
            resultados.append(nums)
    return resultados


def extrair_de_texto_noticia(
    chave: str,
    texto: str,
    concurso_esperado: int | None = None,
    ano_referencia: int | None = None,
    origem: str = "noticia",
) -> dict[str, Any] | None:
    """Extrai um registro de sorteio válido a partir de título/snippet/matéria."""
    if not texto or chave not in SORTEADAS:
        return None
    limpo = _limpar_html(texto)
    # Remove menções a sorteios futuros ("Próximo concurso", "próximo sorteio da Quina, de número 7200...")
    # para não confundir o concurso futuro com o sorteado.
    limpo_atual = re.sub(
        r"(?:o\s+)?pr[óo]xim[oa]\s+(?:concurso|sorteio)\b[^.!?\n]*[.!?\n]?",
        " ",
        limpo,
        flags=re.I,
    )

    concurso: int | None = None
    m_conc = re.search(r"concurso\s*(?:n[º°o.]?\s*)?(?:d[ao]\s+[^0-9]{2,25}\s+)?(\d{1,2}\.?\d{3}|\d{1,5})\b", limpo_atual, re.I)
    if m_conc:
        concurso = _parse_int_br(m_conc.group(1))
    else:
        nome = re.escape(NOMES_BUSCA[chave]).replace(r"\ ", r"\s+")
        nome_ascii = re.escape(
            NOMES_BUSCA[chave].replace("á", "a").replace("ã", "a").replace("é", "e")
        ).replace(r"\ ", r"\s+")
        m_nome = re.search(
            rf"(?:{nome}|{nome_ascii})\s+(?:hoje\s*,?\s*)?(?:concurso\s+)?(\d{{1,2}}\.?\d{{3}}|\d{{3,5}})\b",
            limpo_atual,
            re.I,
        )
        if m_nome:
            concurso = _parse_int_br(m_nome.group(1))

    if concurso_esperado is not None:
        esperado_i = int(concurso_esperado)
        pad_milhar = f"{esperado_i // 1000}\\.?{esperado_i % 1000:03d}" if esperado_i >= 1000 else str(esperado_i)
        if not re.search(rf"\b(?:{esperado_i}|{pad_milhar})\b", limpo_atual):
            return None
        if concurso is not None and concurso != esperado_i:
            return None
        concurso = esperado_i
    elif concurso is None or concurso <= 0:
        return None

    data_iso = _extrair_data(limpo_atual, ano_referencia=ano_referencia)

    trecho = limpo_atual
    if chave == "dupla-sena":
        m_s1 = re.search(
            r"(?:1[º°]|primeiro)\s+sorteio\s*[:\-–]\s*(.+?)(?=(?:2[º°]|segundo)\s+sorteio|premia[çc][ãa]o|$)",
            trecho,
            re.I,
        )
        if m_s1:
            trecho = m_s1.group(1)
        else:
            trecho = re.split(r"(?:2[º°]|segundo)\s+sorteio\s*[:\-–]", trecho, maxsplit=1, flags=re.I)[0]

    k = SORTEADAS[chave]
    dezenas_validas: list[int] | None = None

    if chave == "super-sete":
        m_cols = re.search(
            r"coluna\s*1\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*2\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*3\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*4\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*5\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*6\s*[:\-–]?\s*(\d)\b.{0,20}?"
            r"coluna\s*7\s*[:\-–]?\s*(\d)\b",
            trecho,
            re.I,
        )
        if m_cols:
            dezenas_validas = _normalizar_e_validar_dezenas(chave, [int(m_cols.group(i)) for i in range(1, 8)])

    if dezenas_validas is None:
        mascarado = _mascarar_ruido(trecho)
        gatilhos = [
            r"(?:n[úu]meros?|dezenas?)\s+sortead[oa]s?(?:\s+foram)?\s*[:\-–]?\s*(.+)",
            r"sortead[oa]s?\s*(?:foram)?\s*[:\-–]\s*(.+)",
            r"resultado(?:\s+d[ao]\s+[^:]+)?\s*[:\-–]\s*(.+)",
            r":\s*(.+)",
        ]
        for pat in gatilhos:
            for gm in re.finditer(pat, mascarado, re.I):
                for seq in _candidatos_sequencias(gm.group(1), k):
                    norm = _normalizar_e_validar_dezenas(chave, seq)
                    if norm is not None:
                        dezenas_validas = norm
                        break
                if dezenas_validas is not None:
                    break
            if dezenas_validas is not None:
                break

        if dezenas_validas is None:
            for seq in _candidatos_sequencias(mascarado, k):
                norm = _normalizar_e_validar_dezenas(chave, seq)
                if norm is not None:
                    dezenas_validas = norm
                    break

    if dezenas_validas is None:
        return None

    return {
        "loteria": chave,
        "concurso": concurso,
        "data": data_iso,
        "dezenas": dezenas_validas,
        "premiacoes": _extrair_ganhadores(limpo_atual),
        "acumulado": None,
        "origem": origem,
    }


def parse_acheconcursos(
    chave: str, html_texto: str, ano_referencia: int | None = None
) -> dict[str, Any]:
    """Extrai o último resultado, o histórico recente em tabela e o próximo concurso."""
    spec = get_loteria(chave).spec
    k = SORTEADAS[chave]
    candidatos: dict[int, dict[str, Any]] = {}
    proximo: dict[str, Any] | None = None

    m_desc = re.search(
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
        html_texto,
        re.I,
    ) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
        html_texto,
        re.I,
    )

    if m_desc:
        desc = html_lib.unescape(m_desc.group(1))
        m_cab = re.search(r"concurso\s+(\d+)\s*\((\d{2}/\d{2}/\d{4})\)\s*:\s*([^.]+)", desc, re.I)
        if m_cab:
            n_conc = int(m_cab.group(1))
            d_iso = _extrair_data(m_cab.group(2))
            nums = [int(x) for x in re.findall(r"\d+", m_cab.group(3))]
            dezenas = _normalizar_e_validar_dezenas(chave, nums[:k] if chave == "dupla-sena" and len(nums) >= k else nums)
            if dezenas is not None:
                antes_prox = re.split(r"Pr[óo]ximo\s+concurso", desc, maxsplit=1, flags=re.I)[0]
                candidatos[n_conc] = {
                    "loteria": chave,
                    "concurso": n_conc,
                    "data": d_iso,
                    "dezenas": dezenas,
                    "premiacoes": _extrair_ganhadores(antes_prox),
                    "acumulado": None,
                    "origem": "acheconcursos",
                }
            m_prox = re.search(
                r"Pr[óo]ximo\s+concurso\s*\((\d+)\)\s*:\s*[^,]+,\s*(\d{2})/(\d{2})(?:/(\d{4}))?",
                desc,
                re.I,
            )
            if m_prox:
                n_prox = int(m_prox.group(1))
                dia_p, mes_p = int(m_prox.group(2)), int(m_prox.group(3))
                if m_prox.group(4):
                    d_prox_iso = date(int(m_prox.group(4)), mes_p, dia_p).isoformat()
                else:
                    ref = date.fromisoformat(d_iso) if d_iso else None
                    ano_base = ref.year if ref else ano_referencia
                    d_prox_iso = _resolver_data_curta(dia_p, mes_p, ano_base, data_ref=ref)
                if d_prox_iso:
                    proximo = {"n": n_prox, "d": d_prox_iso}

    for tr in re.findall(r"<tr[^>]*>.*?</tr>", html_texto, re.S | re.I):
        txt = _limpar_html(tr)
        m_row = re.match(r"^\s*(\d{2,5})\s+(\d{2}/\d{2}/\d{4})\s+(.+)$", txt)
        if not m_row:
            continue
        n_conc = int(m_row.group(1))
        d_iso = _extrair_data(m_row.group(2))
        resto = m_row.group(3)
        if chave == "dupla-sena":
            resto = re.split(r"\b2[º°]\b", resto, maxsplit=1)[0]
            resto = re.sub(r"\b1[º°]\b", " ", resto)
        elif chave == "timemania":
            resto = re.split(r"\bTime\s*:", resto, maxsplit=1, flags=re.I)[0]
        elif chave == "dia-de-sorte":
            resto = re.split(r"\bM[êe]s\s*:", resto, maxsplit=1, flags=re.I)[0]
        resto_nums = re.split(r"\b(?:Acumulou|\d+\s+ganhador|Ningu[ée]m)\b", resto, maxsplit=1, flags=re.I)[0]
        nums = [int(x) for x in re.findall(r"\d+", resto_nums)]
        dezenas = _normalizar_e_validar_dezenas(chave, nums)
        if dezenas is None:
            continue
        if n_conc not in candidatos:
            candidatos[n_conc] = {
                "loteria": chave,
                "concurso": n_conc,
                "data": d_iso,
                "dezenas": dezenas,
                "premiacoes": _extrair_ganhadores(resto),
                "acumulado": None,
                "origem": "acheconcursos",
            }

    validos, _ = filtrar_validos(
        spec,
        [{"n": c["concurso"], "d": c["data"], "z": c["dezenas"]} for c in candidatos.values()],
        sorteadas=k,
    )
    validos_ids = {r["n"] for r in validos}
    registros = [candidatos[n] for n in sorted(validos_ids)]
    return {"registros": registros, "proximo": proximo}


def parse_jovempan(chave: str, html_texto: str) -> list[dict[str, Any]]:
    """Extrai resultado de página da Jovem Pan Loterias."""
    spec = get_loteria(chave).spec
    k = SORTEADAS[chave]
    txt = _limpar_html(html_texto)
    candidatos: dict[int, dict[str, Any]] = {}

    padrao = re.compile(
        r"CONCURSO\s+(\d+)\s*\|\s*(\d{2}/\d{2}/\d{4})\s+"
        r"(Acumulou|Premiado|Sem\s+ganhador)\s+"
        r"(?:1[º°]\s*Sorteio\s+)?([\d\s]{3,120}?)"
        r"(?=2[º°]\s*Sorteio|Time|M[êe]s|Ganhadores|Pr[êe]mio|Faixas|Ver|Pr[óo]ximo|$)",
        re.I,
    )
    for m in padrao.finditer(txt):
        n_conc = int(m.group(1))
        d_iso = _extrair_data(m.group(2))
        status_txt = m.group(3)
        nums = [int(x) for x in re.findall(r"\d+", m.group(4))]
        dezenas = _normalizar_e_validar_dezenas(chave, nums)
        if dezenas is None:
            continue
        ganh = _extrair_ganhadores(txt[max(0, m.start() - 300):m.start()] + " " + status_txt)
        candidatos[n_conc] = {
            "loteria": chave,
            "concurso": n_conc,
            "data": d_iso,
            "dezenas": dezenas,
            "premiacoes": ganh,
            "acumulado": None,
            "origem": "jovempan",
        }

    validos, _ = filtrar_validos(
        spec,
        [{"n": c["concurso"], "d": c["data"], "z": c["dezenas"]} for c in candidatos.values()],
        sorteadas=k,
    )
    validos_ids = {r["n"] for r in validos}
    return [candidatos[n] for n in sorted(validos_ids)]


def _desembrulhar_url_rss(link: str) -> str:
    parsed = urllib.parse.urlparse(link.strip())
    if "bing.com" in parsed.netloc and "apiclick" in parsed.path:
        qs = urllib.parse.parse_qs(parsed.query)
        if "url" in qs and qs["url"]:
            return qs["url"][0]
    return link.strip()


def _ano_pubdate(pub_date: str | None) -> int | None:
    if not pub_date:
        return None
    m = re.search(r"\b(20\d{2})\b", pub_date)
    return int(m.group(1)) if m else None


def parse_rss_noticias(
    chave: str,
    xml_texto: str,
    concurso_esperado: int | None = None,
    ano_referencia: int | None = None,
    origem: str = "rss",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extrai sorteios de snippets RSS (Google/Bing) e lista links de portais confiáveis."""
    try:
        root = ET.fromstring(xml_texto)
    except ET.ParseError as exc:
        logger.debug("XML RSS inválido para %s (%s): %s", chave, origem, exc)
        return [], []

    registros: list[dict[str, Any]] = []
    urls: list[str] = []
    vistos: set[str] = set()

    for item in root.findall("./channel/item"):
        title = item.findtext("title") or ""
        desc = item.findtext("description") or ""
        link = _desembrulhar_url_rss(item.findtext("link") or "")
        ano = ano_referencia or _ano_pubdate(item.findtext("pubDate"))
        host = urllib.parse.urlparse(link).netloc.lower()
        fonte_item = f"{origem}:{host}" if host else origem

        reg = extrair_de_texto_noticia(
            chave,
            f"{title}. {desc}",
            concurso_esperado=concurso_esperado,
            ano_referencia=ano,
            origem=fonte_item,
        )
        if reg is not None:
            registros.append(reg)

        if link and any(dom in host for dom in DOMINIOS_CONFIAVEIS) and link not in vistos:
            vistos.add(link)
            urls.append(link)

    return registros, urls


def consolidar_candidatos(
    chave: str,
    candidatos_por_fonte: list[tuple[str, dict[str, Any]]],
    exigir_consenso_se_divergir: bool = True,
) -> dict[str, Any] | None:
    """Consolida candidatos de um mesmo concurso exigindo consenso quando há divergência."""
    if not candidatos_por_fonte:
        return None
    spec = get_loteria(chave).spec
    k = SORTEADAS[chave]

    grupos: dict[tuple[int, ...], list[tuple[str, dict[str, Any]]]] = {}
    for fonte, reg in candidatos_por_fonte:
        dezenas = _normalizar_e_validar_dezenas(chave, [int(v) for v in reg.get("dezenas", [])])
        if dezenas is None:
            continue
        val = validar_historico(spec, [{"n": reg["concurso"], "d": reg.get("data"), "z": dezenas}], sorteadas=k)
        if val["erros"]:
            continue
        reg_limpo = {**reg, "dezenas": dezenas}
        grupos.setdefault(tuple(dezenas), []).append((fonte, reg_limpo))

    if not grupos:
        return None

    ranqueado = sorted(
        grupos.items(),
        key=lambda kv: (len({f for f, _ in kv[1]}), len(kv[1])),
        reverse=True,
    )
    _, melhor_itens = ranqueado[0]
    fontes_melhor = {f for f, _ in melhor_itens}

    if len(ranqueado) > 1:
        _, segundo_itens = ranqueado[1]
        fontes_segundo = {f for f, _ in segundo_itens}
        if exigir_consenso_se_divergir and len(fontes_melhor) <= len(fontes_segundo):
            logger.warning(
                "%s concurso %s: divergência entre fontes sem consenso (%s vs %s); descartado",
                chave,
                melhor_itens[0][1]["concurso"],
                sorted(fontes_melhor),
                sorted(fontes_segundo),
            )
            return None
        if len(fontes_melhor) < 2 and exigir_consenso_se_divergir:
            logger.warning(
                "%s concurso %s: divergência sem confirmação múltipla; descartado",
                chave,
                melhor_itens[0][1]["concurso"],
            )
            return None
    else:
        tem_estruturada = any(
            f in FONTES_ESTRUTURADAS or f.startswith("portal:") for f in fontes_melhor
        )
        if not tem_estruturada and len(melhor_itens) < 2 and len(fontes_melhor) < 2:
            logger.info(
                "%s concurso %s: apenas 1 snippet não estruturado (%s); aguardando confirmação",
                chave,
                melhor_itens[0][1]["concurso"],
                next(iter(fontes_melhor)),
            )
            return None

    # Prefere registro de fonte estruturada que tenha data e premiação preenchidas
    escolhido = max(
        (r for _, r in melhor_itens),
        key=lambda r: (
            str(r.get("origem", "")).split(",")[0] in FONTES_ESTRUTURADAS,
            r.get("data") is not None,
            r.get("premiacoes") is not None,
        ),
    )
    return {
        "loteria": chave,
        "concurso": int(escolhido["concurso"]),
        "data": escolhido.get("data"),
        "dezenas": list(escolhido["dezenas"]),
        "premiacoes": escolhido.get("premiacoes"),
        "acumulado": escolhido.get("acumulado"),
        "origem": ",".join(sorted(fontes_melhor)),
    }


def _http_get_texto(session: requests.Session, url: str) -> str | None:
    try:
        resp = session.get(url, headers=HEADERS_HTML, timeout=TIMEOUT)
    except requests.RequestException as exc:
        logger.debug("Falha HTTP em %s: %s", url, exc)
        return None
    if resp.status_code != 200:
        logger.debug("HTTP %s em %s", resp.status_code, url)
        return None
    return resp.text


def _consultar_herokuapp_latest(session: requests.Session, chave: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    slug = scraper.SLUGS[chave]
    url = f"{scraper.BASE_FALLBACK}/{slug}/latest"
    try:
        resp = session.get(url, headers=scraper.HEADERS, timeout=TIMEOUT)
        if resp.status_code != 200:
            return None, None
        payload = resp.json()
    except Exception:
        return None, None
    reg = scraper.normalizar_resposta(payload, chave)
    prox = None
    if isinstance(payload, dict) and payload.get("proximoConcurso") and payload.get("dataProximoConcurso"):
        try:
            d_iso = scraper._normalizar_data(payload["dataProximoConcurso"])
            if d_iso:
                prox = {"n": int(payload["proximoConcurso"]), "d": d_iso}
        except (TypeError, ValueError):
            prox = None
    return reg, prox


def _buscar_noticias_concurso(
    session: requests.Session, chave: str, numero: int, ano_ref: int | None
) -> list[tuple[str, dict[str, Any]]]:
    encontrados: list[tuple[str, dict[str, Any]]] = []
    nome = NOMES_BUSCA[chave]

    # 1. Jovem Pan por número exato do concurso
    jp_url = f"https://jovempan.com.br/loterias/{SLUGS_JP[chave]}/{numero}/"
    jp_html = _http_get_texto(session, jp_url)
    if jp_html:
        for r in parse_jovempan(chave, jp_html):
            if r["concurso"] == numero:
                encontrados.append(("jovempan", r))

    # 2. Bing News RSS + Google News RSS
    queries = [
        ("bing_rss", f"https://www.bing.com/news/search?q={urllib.parse.quote(f'{nome} {numero} resultado numeros sorteados')}&format=rss&mkt=pt-BR"),
        ("google_rss", f"https://news.google.com/rss/search?q={urllib.parse.quote(f'\"{nome}\" \"{numero}\" resultado')}&hl=pt-BR&gl=BR&ceid=BR:pt-419"),
    ]
    urls_portais: list[str] = []
    for origem, rss_url in queries:
        xml_txt = _http_get_texto(session, rss_url)
        if not xml_txt:
            continue
        regs, urls = parse_rss_noticias(
            chave, xml_txt, concurso_esperado=numero, ano_referencia=ano_ref, origem=origem
        )
        for r in regs:
            encontrados.append((r.get("origem") or origem, r))
        for u in urls:
            if u not in urls_portais:
                urls_portais.append(u)

    # 3. Se ainda tiver menos de 2 fontes, visita até 3 matérias jornalísticas retornadas pelo Google/Bing
    fontes_distintas = {f for f, _ in encontrados}
    if len(fontes_distintas) < 2 and urls_portais:
        for art_url in urls_portais[:3]:
            host = urllib.parse.urlparse(art_url).netloc.lower()
            if "jovempan.com.br" in host and "jovempan" in fontes_distintas:
                continue
            if "acheconcursos.com.br" in host:
                continue
            art_html = _http_get_texto(session, art_url)
            if not art_html:
                continue
            reg = extrair_de_texto_noticia(
                chave,
                art_html,
                concurso_esperado=numero,
                ano_referencia=ano_ref,
                origem=f"portal:{host}",
            )
            if reg is not None:
                encontrados.append((f"portal:{host}", reg))
                fontes_distintas.add(f"portal:{host}")
            if len(fontes_distintas) >= 2:
                break

    return encontrados


def buscar_contingencia(
    chave: str,
    ultimo_local: int,
    ultima_data: str | None = None,
    session: requests.Session | None = None,
    ultimas_dezenas: list[int] | None = None,
    proximo_conhecido: dict[str, Any] | None = None,
    agora: datetime | date | str | None = None,
) -> dict[str, Any]:
    """Busca concursos novos (> ``ultimo_local``) e o próximo sorteio previsto."""
    propria = session is None
    sessao = session if session is not None else requests.Session()
    dt_agora = calendario.agora_brasilia(agora)
    hoje_iso = dt_agora.date().isoformat()
    ano_ref = dt_agora.date().year
    try:
        por_concurso: dict[int, list[tuple[str, dict[str, Any]]]] = {}
        proximo: dict[str, Any] | None = None

        # 1. Espelho rápido (pode trazer proximoConcurso confiável)
        reg_hk, prox_hk = _consultar_herokuapp_latest(sessao, chave)
        if prox_hk is not None:
            proximo = prox_hk
        if reg_hk is not None and reg_hk["concurso"] > ultimo_local:
            por_concurso.setdefault(reg_hk["concurso"], []).append(("herokuapp", reg_hk))

        # 2. Ache Concursos (traz o último, últimos ~15 da tabela e próximo concurso)
        ache_html = _http_get_texto(sessao, f"https://www.acheconcursos.com.br/loterias/{SLUGS_ACHE[chave]}")
        if ache_html:
            ache_res = parse_acheconcursos(chave, ache_html, ano_referencia=ano_ref)
            if ache_res["proximo"] is not None:
                if proximo is None or int(ache_res["proximo"]["n"]) >= int(proximo["n"]):
                    proximo = ache_res["proximo"]
            for reg in ache_res["registros"]:
                if reg["concurso"] > ultimo_local:
                    por_concurso.setdefault(reg["concurso"], []).append(("acheconcursos", reg))

        if (
            proximo is None
            and isinstance(proximo_conhecido, dict)
            and proximo_conhecido.get("d")
            and (proximo_conhecido.get("n") or 0) > ultimo_local
        ):
            proximo = {"n": int(proximo_conhecido["n"]), "d": str(proximo_conhecido["d"])[:10]}

        # 3. Se o calendário indicar defasagem e nada ainda apareceu nas páginas índice, sonda próximos N
        diag = calendario.avaliar_atualizacao(
            chave, ultimo_local, ultima_data, agora=agora, proximo=proximo
        )
        alvos = set(por_concurso.keys())
        if diag["status"] == "defasado":
            for i in range(1, min(diag["sorteios_pendentes"], 5) + 1):
                alvos.add(ultimo_local + i)
        if alvos:
            maior = max(alvos)
            for n in range(ultimo_local + 1, min(maior, ultimo_local + 6) + 1):
                alvos.add(n)

        registros_finais: list[dict[str, Any]] = []
        fontes_usadas: set[str] = set()
        prev_data = str(ultima_data)[:10] if ultima_data else None
        prev_dezenas = list(ultimas_dezenas) if ultimas_dezenas is not None else None
        for n in sorted(alvos):
            if (
                isinstance(proximo, dict)
                and proximo.get("n") is not None
                and proximo.get("d")
                and n >= int(proximo["n"])
                and str(proximo["d"])[:10] > hoje_iso
                and n not in por_concurso
            ):
                logger.info(
                    "%s: concurso %s agendado para %s; interrompendo contingência",
                    chave,
                    n,
                    proximo["d"],
                )
                break
            cands = list(por_concurso.get(n, []))
            fontes_atuais = {f for f, _ in cands}
            if len(fontes_atuais) < 2:
                cands.extend(_buscar_noticias_concurso(sessao, chave, n, ano_ref))
            consolidado = consolidar_candidatos(chave, cands)
            if consolidado is None:
                logger.warning("%s: concurso %s não confirmado; interrompendo contingência", chave, n)
                break
            cand_data = str(consolidado["data"])[:10] if consolidado.get("data") else None
            cand_dez = list(consolidado["dezenas"])
            if prev_dezenas is not None and cand_dez == prev_dezenas and (
                cand_data is None or prev_data is None or cand_data <= prev_data
            ):
                logger.warning(
                    "%s: concurso %s repete dezenas e data do concurso anterior (%s); rejeitado",
                    chave,
                    n,
                    prev_data,
                )
                break
            if cand_data is not None and prev_data is not None and cand_data < prev_data:
                logger.warning(
                    "%s: concurso %s possui data %s anterior ao concurso prévio (%s); rejeitado",
                    chave,
                    n,
                    cand_data,
                    prev_data,
                )
                break
            registros_finais.append(consolidado)
            fontes_usadas.update(consolidado["origem"].split(","))
            prev_dezenas = cand_dez
            prev_data = cand_data or prev_data

        return {
            "registros": registros_finais,
            "proximo": proximo,
            "fontes": sorted(fontes_usadas),
        }
    finally:
        if propria:
            sessao.close()


def _caminho_proximos(diretorio_historico: str | Path | None = None) -> Path:
    return Path(diretorio_historico or historico_repo.DIR_PADRAO) / "proximos.json"


def carregar_proximos(diretorio_historico: str | Path | None = None) -> dict[str, dict[str, Any]]:
    arquivo = _caminho_proximos(diretorio_historico)
    if not arquivo.exists():
        return {}
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def salvar_proximos(
    proximos: dict[str, dict[str, Any]],
    diretorio_historico: str | Path | None = None,
) -> Path:
    arquivo = _caminho_proximos(diretorio_historico)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(
        json.dumps(proximos, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return arquivo


def complementar_atualizacao(
    caminho_db: str | Path,
    resultados_etl: dict[str, dict[str, Any]],
    diretorio_historico: str | Path | None = None,
    session: requests.Session | None = None,
) -> dict[str, dict[str, Any]]:
    """Complementa o ETL padrão usando Google/Bing RSS e portais de notícias.

    Para modalidades que continuarem desatualizadas pelo calendário ou que tenham
    falhado na Caixa, busca os concursos pendentes, valida por consenso, grava
    no SQLite e atualiza ``proximos.json``.
    """
    propria = session is None
    sessao = session if session is not None else requests.Session()
    proximos = carregar_proximos(diretorio_historico)
    relatorio: dict[str, dict[str, Any]] = {}
    try:
        for chave in SORTEADAS:
            df = db.carregar_df(chave, caminho=caminho_db)
            if df is not None and not df.empty:
                ultimo_n = int(df["concurso"].iloc[-1])
                ultima_data = df["data"].iloc[-1]
                ultimas_dezenas = [int(v) for v in df["dezenas"].iloc[-1]]
            else:
                ultimo_n = 0
                ultima_data = None
                ultimas_dezenas = None

            try:
                cont = buscar_contingencia(
                    chave,
                    ultimo_n,
                    ultima_data=ultima_data,
                    session=sessao,
                    ultimas_dezenas=ultimas_dezenas,
                    proximo_conhecido=proximos.get(chave),
                )
            except Exception as exc:
                logger.warning("Contingência falhou para %s: %s", chave, exc)
                relatorio[chave] = {"novos": 0, "fontes": [], "erro": str(exc)}
                continue

            if cont.get("proximo") is not None:
                proximos[chave] = cont["proximo"]

            novos_regs = [r for r in cont["registros"] if int(r["concurso"]) > ultimo_n]
            inseridos = 0
            if novos_regs:
                antes = db.contar_concursos(chave, caminho_db)
                db.upsert_concursos(
                    [
                        {
                            "loteria": r["loteria"],
                            "concurso": r["concurso"],
                            "data": r["data"],
                            "dezenas": r["dezenas"],
                            "premiacoes": r.get("premiacoes"),
                            "acumulado": r.get("acumulado"),
                        }
                        for r in novos_regs
                    ],
                    caminho_db,
                )
                depois = db.contar_concursos(chave, caminho_db)
                inseridos = max(0, depois - antes)
                novo_ultimo = int(novos_regs[-1]["concurso"])
                res_atual = resultados_etl.get(chave, {})
                fonte_ant = res_atual.get("fonte")
                nova_fonte = "caixa+noticias" if fonte_ant == "caixa" else "noticias"
                resultados_etl[chave] = {
                    "loteria": chave,
                    "novos": int(res_atual.get("novos", 0)) + inseridos,
                    "ultimo": max(int(res_atual.get("ultimo") or 0), novo_ultimo),
                    "fonte": nova_fonte,
                    "erro": None,
                }
            relatorio[chave] = {
                "novos": inseridos,
                "fontes": cont.get("fontes", []),
                "proximo": cont.get("proximo"),
            }

        salvar_proximos(proximos, diretorio_historico)
        return relatorio
    finally:
        if propria:
            sessao.close()


__all__ = [
    "NOMES_BUSCA",
    "SLUGS_ACHE",
    "SLUGS_JP",
    "DOMINIOS_CONFIAVEIS",
    "extrair_de_texto_noticia",
    "parse_acheconcursos",
    "parse_jovempan",
    "parse_rss_noticias",
    "consolidar_candidatos",
    "buscar_contingencia",
    "complementar_atualizacao",
    "carregar_proximos",
    "salvar_proximos",
]
