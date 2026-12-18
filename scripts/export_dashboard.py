"""Exporta o histórico para os JSON consumidos pelo dashboard estático.

Uso:
    python scripts/export_dashboard.py [--db data/loterias.db]
        [--historico-dir data/historico] [--saida dashboard/data]

Fonte de verdade: ``data/historico/<modalidade>.jsonl`` (versionado). Se o
arquivo de uma modalidade não existir, usa o SQLite como alternativa.

Saída (em ``dashboard/data``):
    index.json          manifesto leve (metadados e tamanho de cada modalidade)
    <modalidade>.json   estatísticas pré-calculadas (frequência, atraso, soma,
                        repetição, padrões, perfil de score)

Todo o cálculo pesado roda aqui (Python, testado contra scipy); o navegador só
desenha e gera jogos, e baixa apenas a modalidade selecionada.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from src.core import auditoria, scoring  # noqa: E402
from src.core.calendario import DIAS_SORTEIO_JS, avaliar_atualizacao  # noqa: E402
from src.etl import historico as historico_repo  # noqa: E402
from src.etl.noticias import carregar_proximos  # noqa: E402
from src.etl.validacao import filtrar_validos, validar_historico  # noqa: E402
from src.loterias.registry import get_loteria  # noqa: E402
from src.utils import db  # noqa: E402

VERSAO_SCHEMA = 4
# modalidades em que o gerador oferece o filtro "repetidas do concurso anterior" (0 ou 1)
FILTRO_REPETIDAS = {"mega-sena", "quina", "timemania"}
JANELA_EXIBICAO = 15  # concursos mostrados nos painéis de frequência, soma, repetição e padrões
JANELA_PADRAO = 500  # concursos recentes usados para calibrar o score (0 = todos)

MODALIDADES: dict[str, dict] = {
    "mega-sena": {"nome": "Mega-Sena", "posicional": False, "sorteadas": 6},
    "lotofacil": {"nome": "Lotofácil", "posicional": False, "sorteadas": 15},
    "quina": {"nome": "Quina", "posicional": False, "sorteadas": 5},
    "lotomania": {"nome": "Lotomania", "posicional": False, "sorteadas": 20},
    "timemania": {
        "nome": "Timemania",
        "posicional": False,
        "sorteadas": 7,
        "nota": "Sete dezenas por sorteio, mais o Time do Coração (não incluído no histórico de dezenas).",
    },
    "dupla-sena": {
        "nome": "Dupla Sena",
        "posicional": False,
        "sorteadas": 6,
        "nota": "Cada concurso tem dois sorteios; o histórico usa apenas o primeiro.",
    },
    "dia-de-sorte": {
        "nome": "Dia de Sorte",
        "posicional": False,
        "sorteadas": 7,
        "nota": "Sete dezenas por sorteio, mais o Mês da Sorte (não incluído no histórico de dezenas).",
    },
    "super-sete": {"nome": "Super Sete", "posicional": True, "sorteadas": 7},
}


def _carregar_registros(chave: str, caminho_db, diretorio) -> list[dict]:
    registros = historico_repo.ler(chave, diretorio)
    if registros:
        return registros
    if caminho_db is None or not Path(caminho_db).exists():
        return []
    df = db.carregar_df(chave, caminho=caminho_db)
    if df is None or df.empty:
        return []
    saida = []
    for _, linha in df.iterrows():
        item = {
            "n": int(linha["concurso"]),
            "d": linha["data"] if linha["data"] is not None else None,
            "z": [int(v) for v in linha["dezenas"]],
        }
        g = historico_repo.ganhadores_faixa1(linha["premiacoes"])
        if g is not None:
            item["g"] = g
        saida.append(item)
    return saida


def _modalidade(
    chave: str, info: dict, registros: list[dict], validacao: dict,
    janela: int = JANELA_PADRAO, proximo: dict | None = None,
) -> dict:
    spec = get_loteria(chave).spec
    k = info["sorteadas"]  # tamanho real do sorteio (≠ aposta na Timemania/Lotomania)
    draws = [r["z"] for r in registros]
    dias_sorteio = DIAS_SORTEIO_JS[chave]
    prox_valido = (
        {"n": int(proximo["n"]), "d": str(proximo["d"])}
        if registros and isinstance(proximo, dict)
        and proximo.get("d") and (proximo.get("n") or 0) > registros[-1]["n"]
        else None
    )
    base = {
        "chave": chave,
        "nome": info["nome"],
        "min": spec.inicio,
        "max": spec.inicio + spec.universo - 1,
        "sorteadas": k,
        "aposta_min": spec.aposta_min,
        "posicional": info["posicional"],
        "filtro_repetidas": chave in FILTRO_REPETIDAS,
        "nota": info.get("nota"),
        "linhas": spec.linhas,
        "colunas_malha": spec.colunas,
        "dias_sorteio": dias_sorteio,
        "proximo": prox_valido,
    }
    if not draws:
        return {
            **base,
            "n": 0,
            "completo": False,
            "faltantes": 0,
            "vazio": True,
            "conferencia_export": avaliar_atualizacao(chave, None, None, proximo=prox_valido),
        }

    resumo = auditoria.resumir(spec, draws)
    # faixas e limiar calibrados nos concursos reais mais recentes (janela)
    perfil = scoring.calibrar(spec, _df(draws), qtd=k, janela=janela)
    perfil_aposta = None
    if spec.aposta_min != k:
        # o sorteio tem outro tamanho que a aposta (Lotomania, Timemania): não há
        # histórico real de jogos desse tamanho, então este perfil é sintético
        perfil_aposta = scoring.calibrar(spec, None, qtd=spec.aposta_min)

    recentes = []
    for i in range(max(0, len(registros) - JANELA_EXIBICAO), len(registros)):
        anterior = draws[i - 1] if i > 0 else None
        r = perfil.avaliar(draws[i], anterior)
        if anterior is None:
            repetidas = None
        elif info["posicional"]:  # Super Sete: colunas com o mesmo dígito do concurso anterior
            repetidas = sum(1 for a, b in zip(anterior, draws[i]) if a == b)
        else:
            repetidas = len(set(anterior) & set(draws[i]))
        recentes.append(
            {
                "n": registros[i]["n"],
                "d": registros[i].get("d"),
                "z": draws[i],
                "s": r["score"],
                "a": 1 if r["aprovado"] else 0,
                "p": scoring.padrao_linhas(draws[i], spec),
                "r": repetidas,
                "za": anterior,
            }
        )

    # painéis de exibição: só os últimos concursos (a repetição usa um a mais,
    # para que cada um dos últimos 15 seja comparado com o seu antecessor)
    recorte = auditoria.sem_internos(auditoria.resumir(spec, draws[-JANELA_EXIBICAO:]))
    recorte_rep = auditoria.sem_internos(auditoria.resumir(spec, draws[-(JANELA_EXIBICAO + 1):]))
    ultimos = {
        "n": min(JANELA_EXIBICAO, len(draws)),
        "primeiro": {"n": registros[-min(JANELA_EXIBICAO, len(draws))]["n"]},
        "freq_ref": recorte["freq_ref"],
        "soma": recorte["soma"],
        "repeticao": recorte_rep["repeticao"],
        **{c: recorte[c] for c in (
            "freq", "colunas", "padroes", "padroes_distintos",
            "padroes_top3_observado_pct", "padroes_top3_esperado_pct",
        ) if c in recorte},
    }

    saida = {
        **base,
        "n": validacao["n"],
        "completo": validacao["completo"],
        "faltantes": validacao["faltantes"],
        "avisos": validacao["avisos"],
        "primeiro": {"n": registros[0]["n"], "d": registros[0].get("d")},
        "ultimo": {"n": registros[-1]["n"], "d": registros[-1].get("d"), "z": draws[-1]},
        "conferencia_export": avaliar_atualizacao(
            chave, registros[-1]["n"], registros[-1].get("d"), proximo=prox_valido
        ),
        "recentes": recentes,
        # séries completas só onde o histórico inteiro faz sentido (atraso atual,
        # tipicidade, padrões top 3 do gerador, resumo geral)
        **auditoria.sem_internos(resumo),
        "ultimos": ultimos,
        "perfil": perfil.como_dict(),
        "perfil_aposta": perfil_aposta.como_dict() if perfil_aposta else None,
    }
    return saida


def _df(draws: list[list[int]]):
    import pandas as pd

    return pd.DataFrame({"dezenas": draws})


def exportar(
    caminho_db,
    diretorio_historico,
    destino: str | Path,
    janela: int = JANELA_PADRAO,
) -> dict:
    """Lê as modalidades e grava ``index.json`` + um JSON por modalidade."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    hoje = datetime.now().date().isoformat()
    proximos = carregar_proximos(diretorio_historico)
    indice: dict = {
        "versao": VERSAO_SCHEMA,
        "gerado_em": hoje,
        "fonte": "Loterias Caixa (dados públicos de sorteio)",
        "loterias": {},
    }
    erros_fatais: list[str] = []
    for chave, info in MODALIDADES.items():
        registros = _carregar_registros(chave, caminho_db, diretorio_historico)
        registros.sort(key=lambda r: r["n"])
        spec = get_loteria(chave).spec
        registros, ruins = filtrar_validos(spec, registros, info["sorteadas"])
        for r in ruins:
            print(f"::warning::{chave}: concurso {r['n']} ignorado (dezenas inválidas)")
        validacao = validar_historico(spec, registros, sorteadas=info["sorteadas"])
        for erro in validacao["erros"]:
            erros_fatais.append(f"{chave}: {erro}")
        dados = _modalidade(
            chave, info, registros, validacao, janela, proximo=proximos.get(chave)
        )
        dados["gerado_em"] = hoje
        arquivo = destino / f"{chave}.json"
        with arquivo.open("w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=False, separators=(",", ":"))
        indice["loterias"][chave] = {
            "nome": info["nome"],
            "posicional": info["posicional"],
            "n": dados["n"],
            "completo": dados["completo"],
            "faltantes": dados["faltantes"],
            "dias_sorteio": dados["dias_sorteio"],
            "proximo": dados["proximo"],
            "ultimo": {
                "n": dados.get("ultimo", {}).get("n"),
                "d": dados.get("ultimo", {}).get("d"),
            },
            "arquivo": f"data/{chave}.json",
            "avisos": dados.get("avisos", []),
        }
    with (destino / "index.json").open("w", encoding="utf-8") as fh:
        json.dump(indice, fh, ensure_ascii=False, separators=(",", ":"))
    if erros_fatais:
        raise ValueError("Histórico inválido:\n  " + "\n  ".join(erros_fatais))
    return indice


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=None, help="SQLite de apoio (padrão: data/loterias.db)")
    parser.add_argument("--historico-dir", default=None, help="pasta dos .jsonl (padrão: data/historico)")
    parser.add_argument("--saida", default=str(RAIZ / "dashboard" / "data"), help="pasta de saída")
    parser.add_argument("--janela", type=int, default=JANELA_PADRAO,
                        help="concursos recentes que calibram o score (0 = todo o histórico)")
    args = parser.parse_args(argv)

    caminho_db = args.db or db.DEFAULT_DB
    try:
        indice = exportar(caminho_db, args.historico_dir, args.saida, janela=args.janela)
    except ValueError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 3
    total = sum(item["n"] for item in indice["loterias"].values())
    print(f"Exportados {total} concursos de {len(indice['loterias'])} modalidades -> {args.saida}")
    for chave, item in indice["loterias"].items():
        marca = "completo" if item["completo"] else f"INCOMPLETO (faltam {item['faltantes']})"
        print(f"  {item['nome']:<12} {item['n']:>5} concursos  {marca}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
