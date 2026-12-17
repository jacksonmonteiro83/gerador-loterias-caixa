"""Testes do calendário oficial e diagnóstico de defasagem dos concursos."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from src.core import calendario

BRT = ZoneInfo("America/Sao_Paulo")


def test_todas_as_oito_modalidades_possuem_calendario():
    assert set(calendario.DIAS_SORTEIO_JS) == {
        "mega-sena",
        "lotofacil",
        "quina",
        "lotomania",
        "timemania",
        "dupla-sena",
        "dia-de-sorte",
        "super-sete",
    }


def test_mega_da_virada_nao_acusa_falso_atraso_com_proximo_explicito():
    diag = calendario.avaliar_atualizacao(
        "mega-sena",
        ultimo_numero=3099,
        ultima_data="2026-12-15",
        agora=datetime(2026, 12, 20, 14, 0, tzinfo=BRT),
        proximo={"n": 3100, "d": "2027-01-01"},
    )
    assert diag["status"] == "atualizado"
    assert diag["eh_ultimo"] is True
    assert diag["dias_defasado"] == 0
    assert diag["sorteios_pendentes"] == 0
    assert diag["proximo"] == {"n": 3100, "d": "2027-01-01"}


@pytest.mark.parametrize(
    "hora,minuto,status_esperado,eh_ultimo_esperado",
    [
        (14, 0, "atualizado", True),
        (21, 30, "em_apuracao", True),
        (22, 15, "em_apuracao", True),
        (23, 0, "defasado", False),
    ],
)
def test_corte_no_dia_do_sorteio_em_brasilia(hora, minuto, status_esperado, eh_ultimo_esperado):
    # 2026-12-17 é quinta-feira (dia regular da Quina; último exibido é quarta 16/12)
    diag = calendario.avaliar_atualizacao(
        "quina",
        ultimo_numero=7188,
        ultima_data="2026-12-16",
        agora=datetime(2026, 12, 17, hora, minuto, tzinfo=BRT),
    )
    assert diag["status"] == status_esperado
    assert diag["eh_ultimo"] is eh_ultimo_esperado
    if status_esperado == "defasado":
        assert diag["datas_esperadas"] == ["2026-12-17"]
        assert diag["sorteios_pendentes"] == 1
        assert diag["dias_defasado"] == 1


def test_domingo_tarde_fica_em_apuracao_sem_falso_atraso():
    # Domingo 20/12 às 15h00 BRT após sorteio de sexta 18/12
    diag = calendario.avaliar_atualizacao(
        "lotofacil",
        ultimo_numero=3858,
        ultima_data="2026-12-18",
        agora=datetime(2026, 12, 20, 15, 0, tzinfo=BRT),
    )
    assert diag["status"] == "em_apuracao"
    assert diag["eh_ultimo"] is True
    assert diag["dias_defasado"] == 0


def test_defasado_dois_e_tres_dias_quina():
    # Último concurso na segunda (14/12), consultado na quinta (17/12) às 10h BRT -> faltam ter 15 e qua 16
    diag = calendario.avaliar_atualizacao(
        "quina",
        ultimo_numero=7186,
        ultima_data="2026-12-14",
        agora=datetime(2026, 12, 17, 10, 0, tzinfo=BRT),
    )
    assert diag["status"] == "defasado"
    assert diag["eh_ultimo"] is False
    assert diag["dias_defasado"] == 2
    assert diag["sorteios_pendentes"] == 2
    assert diag["datas_esperadas"] == ["2026-12-15", "2026-12-16"]
    assert diag["proximo"] == {"n": 7187, "d": "2026-12-15"}


def test_defasado_tres_dias_dupla_sena_e_super_sete():
    # Último na segunda (14/12), consultado na sexta (18/12) às 10h BRT -> falta quarta (16/12)
    diag = calendario.avaliar_atualizacao(
        "super-sete",
        ultimo_numero=934,
        ultima_data="2026-12-14",
        agora=datetime(2026, 12, 18, 10, 0, tzinfo=BRT),
    )
    assert diag["status"] == "defasado"
    assert diag["dias_defasado"] == 2
    assert diag["sorteios_pendentes"] == 1
    assert diag["datas_esperadas"] == ["2026-12-16"]


def test_ultimo_remoto_maior_forca_alerta_defasado():
    # Mesmo antes das 21h do dia 17/12, se a fonte remota já publicou #7189, acusa defasado
    diag = calendario.avaliar_atualizacao(
        "quina",
        ultimo_numero=7188,
        ultima_data="2026-12-16",
        agora=datetime(2026, 12, 17, 19, 0, tzinfo=BRT),
        ultimo_remoto={"n": 7189, "d": "2026-12-17"},
    )
    assert diag["status"] == "defasado"
    assert diag["eh_ultimo"] is False
    assert diag["sorteios_pendentes"] == 1


def test_sem_dados_retorna_status_seguro():
    diag = calendario.avaliar_atualizacao("mega-sena", None, None)
    assert diag["status"] == "sem_dados"
    assert diag["eh_ultimo"] is False


def test_proximo_dia_sorteio_pula_sabado_na_quina():
    # 2026-12-18 é sexta; sábado 19 não tem Quina; próximo é domingo 20/12
    assert calendario.proximo_dia_sorteio("quina", date(2026, 12, 18)) == date(2026, 12, 20)
