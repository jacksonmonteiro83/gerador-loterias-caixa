"""Calendário oficial de sorteios e diagnóstico de defasagem dos concursos.

Usa o fuso horário de Brasília (``America/Sao_Paulo``) e as regras semanais
vigentes das Loterias Caixa, respeitando o horário de apuração e eventuais
datas explícitas de próximo concurso (ex.: Mega da Virada, Quina de São João
ou pausas de feriados).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

__all__ = [
    "BRT",
    "DIAS_SORTEIO_JS",
    "CORTE_HORA",
    "CORTE_MINUTO",
    "dia_semana_js",
    "agora_brasilia",
    "proximo_dia_sorteio",
    "avaliar_atualizacao",
]

BRT = ZoneInfo("America/Sao_Paulo")

#: Dias da semana com sorteio regular na convenção JS (0=domingo .. 6=sábado).
DIAS_SORTEIO_JS: dict[str, list[int]] = {
    "lotofacil": [0, 1, 2, 3, 4, 5],
    "quina": [0, 1, 2, 3, 4, 5],
    "dia-de-sorte": [0, 1, 2, 3, 4, 5],
    "mega-sena": [0, 2, 4],
    "timemania": [0, 2, 4],
    "dupla-sena": [1, 3, 5],
    "lotomania": [1, 3, 5],
    "super-sete": [1, 3, 5],
}

#: Após 22h15 (horário de Brasília) um sorteio do dia já deveria estar apurado.
CORTE_HORA = 22
CORTE_MINUTO = 15
_MINUTOS_CORTE = CORTE_HORA * 60 + CORTE_MINUTO
_MINUTOS_INICIO_SEMANA = 21 * 60
_MINUTOS_INICIO_DOMINGO = 11 * 60


def _normalizar_chave(chave: str) -> str:
    texto = str(chave).strip().lower().replace("_", "-").replace(" ", "-")
    if texto not in DIAS_SORTEIO_JS:
        raise KeyError(f"Modalidade sem calendário cadastrado: {chave!r}")
    return texto


def dia_semana_js(data: date) -> int:
    """Converte ``date.weekday()`` (0=seg..6=dom) para JS (0=dom..6=sáb)."""
    return (data.weekday() + 1) % 7


def agora_brasilia(agora: datetime | date | str | None = None) -> datetime:
    """Normaliza um instante de referência para ``America/Sao_Paulo``."""
    if agora is None:
        return datetime.now(BRT)
    if isinstance(agora, str):
        texto = agora.strip()
        if len(texto) == 10:
            return datetime.combine(date.fromisoformat(texto), time(12, 0), tzinfo=BRT)
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        return dt.replace(tzinfo=BRT) if dt.tzinfo is None else dt.astimezone(BRT)
    if isinstance(agora, datetime):
        return agora.replace(tzinfo=BRT) if agora.tzinfo is None else agora.astimezone(BRT)
    if isinstance(agora, date):
        return datetime.combine(agora, time(12, 0), tzinfo=BRT)
    raise TypeError(f"Instante inválido: {agora!r}")


def proximo_dia_sorteio(chave: str, apos_data: date) -> date:
    """Devolve o próximo dia regular de sorteio estritamente posterior a ``apos_data``."""
    key = _normalizar_chave(chave)
    dias = set(DIAS_SORTEIO_JS[key])
    candidato = apos_data + timedelta(days=1)
    for _ in range(14):
        if dia_semana_js(candidato) in dias:
            return candidato
        candidato += timedelta(days=1)
    return candidato  # pragma: no cover - defensivo


def _parse_data_iso(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    try:
        return date.fromisoformat(valor.strip()[:10])
    except ValueError:
        return None


def _fmt_br(iso: str | None) -> str:
    if not iso or len(iso) < 10:
        return "—"
    ano, mes, dia = iso[:10].split("-")
    return f"{dia}/{mes}/{ano}"


def _fase_no_dia(data: date, minutos: int) -> str:
    inicio = _MINUTOS_INICIO_DOMINGO if dia_semana_js(data) == 0 else _MINUTOS_INICIO_SEMANA
    if minutos < inicio:
        return "antes"
    if minutos <= _MINUTOS_CORTE:
        return "apuracao"
    return "encerrado"


def avaliar_atualizacao(
    chave: str,
    ultimo_numero: int | None,
    ultima_data: str | None,
    agora: datetime | date | str | None = None,
    proximo: dict[str, Any] | None = None,
    ultimo_remoto: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Avalia se o último concurso exibido está atualizado ou defasado.

    Retorna dicionário com ``status`` (``"atualizado"`` | ``"em_apuracao"`` |
    ``"defasado"`` | ``"sem_dados"``), ``eh_ultimo``, ``dias_defasado``,
    ``sorteios_pendentes``, ``datas_esperadas``, ``proximo`` e ``mensagem``.
    """
    key = _normalizar_chave(chave)
    d_ultimo = _parse_data_iso(ultima_data)
    if not ultimo_numero or d_ultimo is None:
        return {
            "status": "sem_dados",
            "eh_ultimo": False,
            "dias_defasado": 0,
            "sorteios_pendentes": 0,
            "datas_esperadas": [],
            "proximo": proximo,
            "mensagem": "Sem data do último concurso para conferência.",
        }

    ultimo_n = int(ultimo_numero)
    dt_agora = agora_brasilia(agora)
    hoje = dt_agora.date()
    minutos = dt_agora.hour * 60 + dt_agora.minute
    dias_regulares = set(DIAS_SORTEIO_JS[key])

    d_prox: date | None = None
    n_prox: int | None = None
    if isinstance(proximo, dict):
        cand_data = _parse_data_iso(proximo.get("d"))
        cand_n = proximo.get("n")
        n_val = int(cand_n) if cand_n is not None else None
        if cand_data is not None and cand_data > d_ultimo and (n_val is None or n_val > ultimo_n):
            d_prox = cand_data
            n_prox = n_val

    remoto_supera = (
        isinstance(ultimo_remoto, dict)
        and ultimo_remoto.get("n") is not None
        and int(ultimo_remoto["n"]) > ultimo_n
    )

    datas_esperadas: list[str] = []
    em_apuracao_hoje = False

    if d_prox is not None:
        if hoje == d_prox:
            fase = _fase_no_dia(hoje, minutos)
            if fase == "encerrado":
                datas_esperadas.append(d_prox.isoformat())
            elif fase == "apuracao":
                em_apuracao_hoje = True
        elif hoje > d_prox:
            datas_esperadas.append(d_prox.isoformat())
            cursor = d_prox + timedelta(days=1)
            while cursor <= hoje:
                if dia_semana_js(cursor) in dias_regulares:
                    if cursor < hoje:
                        datas_esperadas.append(cursor.isoformat())
                    else:
                        fase = _fase_no_dia(hoje, minutos)
                        if fase == "encerrado":
                            datas_esperadas.append(cursor.isoformat())
                        elif fase == "apuracao":
                            em_apuracao_hoje = True
                cursor += timedelta(days=1)
    else:
        cursor = d_ultimo + timedelta(days=1)
        while cursor <= hoje:
            if dia_semana_js(cursor) in dias_regulares:
                if cursor < hoje:
                    datas_esperadas.append(cursor.isoformat())
                else:
                    fase = _fase_no_dia(hoje, minutos)
                    if fase == "encerrado":
                        datas_esperadas.append(cursor.isoformat())
                    elif fase == "apuracao":
                        em_apuracao_hoje = True
            cursor += timedelta(days=1)

    if remoto_supera:
        remoto_n = int(ultimo_remoto["n"])  # type: ignore[index]
        faltam_remoto = remoto_n - ultimo_n
        sorteios_pendentes = max(len(datas_esperadas), faltam_remoto)
        if datas_esperadas:
            d_ref = date.fromisoformat(datas_esperadas[0])
            dias_defasado = max(1, (hoje - d_ref).days)
        elif d_prox is not None and hoje >= d_prox:
            dias_defasado = max(1, (hoje - d_prox).days)
        elif hoje > d_ultimo:
            dias_defasado = max(1, (hoje - d_ultimo).days)
        else:
            dias_defasado = 1

        if d_prox is not None:
            d_next_iso = d_prox.isoformat()
        elif datas_esperadas:
            d_next_iso = datas_esperadas[0]
        elif isinstance(ultimo_remoto, dict) and _parse_data_iso(ultimo_remoto.get("d")):
            d_next_iso = str(ultimo_remoto["d"])[:10]
        else:
            d_next_iso = proximo_dia_sorteio(key, d_ultimo).isoformat()

        proximo_calc = {"n": ultimo_n + 1, "d": d_next_iso}
        return {
            "status": "defasado",
            "eh_ultimo": False,
            "dias_defasado": dias_defasado,
            "sorteios_pendentes": sorteios_pendentes,
            "datas_esperadas": datas_esperadas,
            "proximo": proximo_calc,
            "mensagem": (
                f"Defasado: o concurso #{remoto_n} já foi divulgado "
                f"(página exibindo #{ultimo_n})."
            ),
        }

    if datas_esperadas:
        sorteios_pendentes = len(datas_esperadas)
        d_ref = date.fromisoformat(datas_esperadas[0])
        dias_defasado = max(1, (hoje - d_ref).days)
        proximo_calc = {"n": ultimo_n + 1, "d": datas_esperadas[0]}
        return {
            "status": "defasado",
            "eh_ultimo": False,
            "dias_defasado": dias_defasado,
            "sorteios_pendentes": sorteios_pendentes,
            "datas_esperadas": datas_esperadas,
            "proximo": proximo_calc,
            "mensagem": (
                f"Defasado há {dias_defasado} dia(s): {sorteios_pendentes} "
                f"sorteio(s) esperado(s) desde {_fmt_br(datas_esperadas[0])}."
            ),
        }

    if em_apuracao_hoje:
        d_next = d_prox if (d_prox is not None and d_prox >= hoje) else hoje
        proximo_calc = {"n": n_prox or (ultimo_n + 1), "d": d_next.isoformat()}
        return {
            "status": "em_apuracao",
            "eh_ultimo": True,
            "dias_defasado": 0,
            "sorteios_pendentes": 0,
            "datas_esperadas": [],
            "proximo": proximo_calc,
            "mensagem": (
                f"Sorteio de hoje ({_fmt_br(d_next.isoformat())}) em apuração; "
                f"#{ultimo_n} é o último resultado apurado."
            ),
        }

    if d_prox is not None and d_prox >= hoje:
        proximo_calc = {"n": n_prox or (ultimo_n + 1), "d": d_prox.isoformat()}
    elif d_ultimo >= hoje:
        proximo_calc = {
            "n": ultimo_n + 1,
            "d": proximo_dia_sorteio(key, d_ultimo).isoformat(),
        }
    elif dia_semana_js(hoje) in dias_regulares:
        proximo_calc = {"n": ultimo_n + 1, "d": hoje.isoformat()}
    else:
        proximo_calc = {
            "n": ultimo_n + 1,
            "d": proximo_dia_sorteio(key, hoje).isoformat(),
        }

    return {
        "status": "atualizado",
        "eh_ultimo": True,
        "dias_defasado": 0,
        "sorteios_pendentes": 0,
        "datas_esperadas": [],
        "proximo": proximo_calc,
        "mensagem": (
            f"Último concurso confirmado (#{ultimo_n}, {_fmt_br(d_ultimo.isoformat())}). "
            f"Próximo sorteio previsto: {_fmt_br(proximo_calc['d'])}."
        ),
    }
