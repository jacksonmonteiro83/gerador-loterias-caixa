"""CLI e teste de integração do Gerador de Jogos — Loterias Caixa.

Uso:
    python main.py                      # demo das 8 modalidades (offline-safe)
    python main.py --loteria mega-sena --jogos 5 --seed 42
    python main.py --atualizar          # baixa concursos novos (incremental)
    python main.py --atualizar --completo   # preenche o histórico inteiro (backfill)
    python main.py --regras             # tabela de regras oficiais
    python main.py --json               # saída estruturada

Código de saída 0 quando todas as verificações passam, 1 caso contrário.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

import pandas as pd

from src.core import calendario, scoring
from src.core.models import FiltroConfig, LotteryConfig, ValidacaoError
from src.etl import historico as historico_repo
from src.etl import noticias
from src.etl.loader import CATALOGO, gerador_sintetico
from src.etl.loader import atualizar_todas as etl_atualizar_todas
from src.loterias.registry import criar, get_loteria, listar_loterias
from src.utils.db import DEFAULT_DB, carregar_df, contar_concursos

RAIZ = Path(__file__).resolve().parent
HISTORICO_SINTETICO = 100


# --------------------------------------------------------------------------
# utilidades
# --------------------------------------------------------------------------
def _utf8() -> None:
    """Garante acentuação correta no console do Windows."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:  # pragma: no cover - stream sem reconfigure
            pass


def _faixa(texto: str) -> tuple[int, int]:
    """Converte ``"3-5"`` (ou ``"3,5"``) em ``(3, 5)``."""
    partes = texto.replace(",", "-").split("-")
    if len(partes) != 2:
        raise argparse.ArgumentTypeError(f"faixa inválida: {texto!r} (use min-max)")
    try:
        minimo, maximo = int(partes[0]), int(partes[1])
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"faixa inválida: {texto!r}") from exc
    if minimo > maximo:
        raise argparse.ArgumentTypeError(f"faixa invertida: {texto!r}")
    return (minimo, maximo)


def _lista(texto: str) -> list[int]:
    """Converte ``"4,7,23"`` em ``[4, 7, 23]``."""
    itens = [p for p in texto.replace(";", ",").split(",") if p.strip()]
    try:
        return [int(p) for p in itens]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"lista inválida: {texto!r}") from exc


def formatar(jogo: Sequence[int], posicional: bool = False) -> str:
    if posicional:
        return " ".join(str(int(d)) for d in jogo)
    return " ".join(f"{int(d):02d}" for d in jogo)


def historico_de(key: str, caminho: Path, offline: bool) -> tuple[pd.DataFrame | None, str]:
    """Histórico do SQLite quando existir; senão, histórico sintético em memória."""
    if not offline and Path(caminho).exists():
        try:
            df = carregar_df(key, caminho=caminho)
            if not df.empty:
                return df, "sqlite"
        except Exception as exc:  # banco corrompido/incompatível: degrada
            print(f"  ! banco ilegível ({exc}); usando histórico sintético",
                  file=sys.stderr)
    registros = gerador_sintetico(key, HISTORICO_SINTETICO)
    return pd.DataFrame(registros), "offline-sintetico"


# --------------------------------------------------------------------------
# verificação
# --------------------------------------------------------------------------
def lista_padroes(texto: str) -> list[str]:
    """Padrões explícitos da CLI: ``"2-1-1-1,1-1-1-1-1,2-2-1"``."""
    itens = [parte.strip() for parte in texto.replace(";", ",").split(",")]
    return [parte for parte in itens if parte]


def padroes_do_cli(
    args: argparse.Namespace,
    spec: Any,
    historico: pd.DataFrame | None,
    qtd: int,
    permite_auto: bool = True,
) -> list[str] | None:
    """Resolve os padrões de linha pedidos (ou o top 3 automático).

    O automático só entra para jogos do tamanho do sorteio, sem restrições de
    histórico, e apenas quando o top 3 cobre ao menos 50% dos concursos — caso
    contrário o filtro seria mais caro do que vale.
    """
    if args.sem_padroes:
        return None
    if args.padroes:
        texto = args.padroes.strip().lower()
        if texto.startswith("top"):
            try:
                n = int(texto[3:])
            except ValueError as exc:
                raise ValidacaoError(
                    f"padrões inválidos: {args.padroes!r} (use top3/top5 ou lista)"
                ) from exc
            return scoring.top_padroes(spec, historico, n=n)
        return lista_padroes(args.padroes)
    if not permite_auto:
        return None
    if (
        spec.tipo != "conjunto"
        or qtd != int(spec.sorteadas)
        or historico is None
        or historico.empty
    ):
        return None
    tabela = scoring.frequencias_padroes(spec, historico, limite=3)
    if not tabela or sum(item["percentual"] for item in tabela) < 50:
        return None
    return [item["padrao"] for item in tabela]


def verificar(loteria: Any, jogos: list[list[int]], config: LotteryConfig) -> list[str]:
    """Confere os critérios de aceite sobre os jogos gerados."""
    problemas: list[str] = []
    spec = loteria.spec
    posicional = spec.tipo == "posicional"

    if len(jogos) != config.qtd_jogos:
        problemas.append(f"esperados {config.qtd_jogos} jogos, obtidos {len(jogos)}")

    if not posicional and len({tuple(j) for j in jogos}) != len(jogos):
        problemas.append("jogos duplicados")

    for indice, jogo in enumerate(jogos, start=1):
        try:
            loteria.validar(jogo)
        except ValidacaoError as exc:
            problemas.append(f"jogo {indice} inválido: {exc}")
            continue
        if not loteria.atende_filtros(jogo):
            problemas.append(f"jogo {indice} viola os filtros")
        if config.dezenas_fixas:
            if not posicional and not set(config.dezenas_fixas) <= set(jogo):
                problemas.append(f"jogo {indice} sem todas as dezenas fixas")
        if config.dezenas_excluidas:
            if set(config.dezenas_excluidas) & set(jogo):
                problemas.append(f"jogo {indice} contém dezena excluída")
        if config.repetidas_concurso_anterior is not None:
            repetidas = loteria.analisar(jogo)["repetidas_ultimo"]
            if repetidas != config.repetidas_concurso_anterior:
                problemas.append(
                    f"jogo {indice} repete {repetidas}x o último concurso "
                    f"(esperado {config.repetidas_concurso_anterior})"
                )
        if config.padroes_linha and loteria.padrao_linhas(jogo) not in set(
            config.padroes_linha
        ):
            problemas.append(
                f"jogo {indice} tem padrão {loteria.padrao_linhas(jogo)} "
                f"(permitidos: {','.join(config.padroes_linha)})"
            )
    return problemas


def filtros_do_cli(args: argparse.Namespace) -> FiltroConfig:
    return FiltroConfig(
        pares=args.pares,
        impares=args.impares,
        primos=args.primos,
        moldura=args.moldura,
        miolo=args.miolo,
        soma=args.soma,
        quadrante_min=args.quadrante_min,
        quadrante_max=args.quadrante_max,
    )


def config_restricoes(
    spec: Any, seed: int | None, historico: pd.DataFrame | None
) -> LotteryConfig:
    """Cenário com fixas, excluídas, repetição e contaminação controladas.

    Os valores são derivados do histórico e da própria regra, para que o
    cenário seja sempre matematicamente possível (ex.: na Lotofácil um jogo de
    15 dezenas com apenas 21 dezenas livres não poderia repetir só 2).
    """
    posicional = spec.tipo == "posicional"
    inicio = 0 if posicional else 1
    fim = (spec.universo - 1) if posicional else spec.universo
    qtd = int(spec.qtd_padrao)

    ultimo: set[int] = set()
    if historico is not None and not historico.empty:
        ultimo = {int(d) for d in historico["dezenas"].iloc[-1]}

    if posicional:
        excluidas = [fim]
        fixas = [inicio] if inicio not in excluidas else []
        repetidas = 1
        contaminacao = spec.sorteadas
    else:
        # Excluir/fixar dezenas fora do último concurso mantém o cálculo previsível.
        excluidas = [d for d in range(fim, inicio - 1, -1) if d not in ultimo][:2]
        fixas = [
            d for d in range(inicio, fim + 1)
            if d not in ultimo and d not in excluidas
        ][:2]

        livres = spec.universo - len(excluidas) - len(fixas)
        repetiveis = len(ultimo - set(excluidas) - set(fixas))
        fora_do_ultimo = livres - repetiveis
        soltas = qtd - len(fixas)

        esperadas = round(qtd * spec.sorteadas / spec.universo)
        repetidas = max(esperadas, soltas - fora_do_ultimo, 1)
        repetidas = min(repetidas, repetiveis, soltas - 1)
        contaminacao = max(spec.sorteadas - 2, 1)

    return LotteryConfig(
        qtd_jogos=2,
        dezenas_fixas=fixas,
        dezenas_excluidas=excluidas,
        repetidas_concurso_anterior=repetidas,
        contaminacao_maxima=contaminacao,
        max_tentativas=200_000,
        seed=seed,
    )


# --------------------------------------------------------------------------
# ações
# --------------------------------------------------------------------------
def acao_regras() -> int:
    print(f"{'Modalidade':<13} {'Universo':>10} {'Sort.':>6} {'Aposta':>8} {'Grade':>7}  Tipo")
    print("-" * 68)
    for item in listar_loterias():
        classe = get_loteria(item["key"])
        spec = classe.spec
        universo = (
            f"0-{spec.universo - 1}"
            if spec.tipo == "posicional"
            else f"{spec.inicio}-{spec.universo}"
        )
        aposta = (
            str(spec.aposta_min)
            if spec.aposta_min == spec.aposta_max
            else f"{spec.aposta_min}-{spec.aposta_max}"
        )
        grade = f"{spec.colunas}x{spec.linhas}"
        print(
            f"{spec.nome:<13} {universo:>10} {spec.sorteadas:>6} {aposta:>8} "
            f"{grade:>7}  {spec.tipo}"
        )
    return 0


def acao_atualizar(
    caminho: Path,
    offline: bool,
    completo: bool = False,
    maximo: int | None = None,
    diretorio_historico: Path | None = None,
) -> int:
    print(f"Atualizando histórico em {caminho} ...")
    chaves = list(CATALOGO)
    if not offline:
        # O SQLite é descartável (nasce vazio no CI): o histórico acumulado vive
        # em data/historico/*.jsonl e é recarregado antes de baixar só o que falta.
        carregados = historico_repo.hidratar(chaves, caminho, diretorio_historico)
        print(f"Histórico versionado carregado: {sum(carregados.values())} concursos")
    resultados = etl_atualizar_todas(
        caminho=caminho, offline=offline, completo=completo, maximo=maximo
    )
    proximos: dict[str, dict] = {}
    if not offline:
        noticias.complementar_atualizacao(
            caminho, resultados, diretorio_historico=diretorio_historico
        )
        proximos = noticias.carregar_proximos(diretorio_historico)
        # só persiste modalidades com dados reais (Caixa ou consenso de notícias):
        # dados sintéticos de fallback nunca entram no histórico versionado
        reais = [
            k
            for k, r in resultados.items()
            if r.get("fonte") in ("caixa", "noticias", "caixa+noticias")
        ]
        historico_repo.exportar(reais, caminho, diretorio_historico)
    print(f"\n{'Modalidade':<13} {'Novos':>6} {'Último':>7} {'Total':>6}  {'Fonte':<15} Status")
    print("-" * 78)
    for key, res in resultados.items():
        total = contar_concursos(key, caminho=caminho)
        status_txt = "sintético" if offline else "—"
        if not offline and total > 0:
            df = carregar_df(key, caminho=caminho, limite=1)
            if not df.empty:
                diag = calendario.avaliar_atualizacao(
                    key,
                    int(df["concurso"].iloc[-1]),
                    df["data"].iloc[-1],
                    proximo=proximos.get(key),
                )
                if diag["status"] == "atualizado":
                    status_txt = "em dia"
                elif diag["status"] == "em_apuracao":
                    status_txt = "em apuração"
                elif diag["status"] == "defasado":
                    status_txt = f"defasado ({diag['dias_defasado']}d)"
                else:
                    status_txt = diag["status"]
        print(
            f"{key:<13} {res.get('novos', 0):>6} {res.get('ultimo') or 0:>7} "
            f"{total:>6}  {res.get('fonte', '?'):<15} {status_txt}"
            + (f" ({res['erro']})" if res.get("erro") else "")
        )
    if offline:
        return 0
    # Falha se alguma modalidade ficou sem dados reais (fallback/sintético):
    # dados falsos nunca devem ser publicados como se fossem reais.
    falhas = [
        key
        for key, res in resultados.items()
        if res.get("fonte") not in ("caixa", "noticias", "caixa+noticias")
    ]
    if falhas:
        print(f"\nAVISO: modalidades sem dados reais: {', '.join(falhas)}")
        return 2
    return 0


def acao_score(args: argparse.Namespace) -> int:
    """Tabela de score dos últimos concursos (modelo adaptativo)."""
    key = args.loteria
    if not key:
        print("erro: --score exige --loteria (ex.: --loteria timemania)")
        return 2
    classe = get_loteria(key)
    df, fonte = historico_de(key, args.db, args.offline)
    if df is None or df.empty:
        print(f"erro: sem histórico para {key}")
        return 1
    inst = classe(config=LotteryConfig(seed=args.seed), historico=df)
    qtd = len(df["dezenas"].iloc[-1])
    perfil = inst.perfil_score_para(qtd)
    registros = df.tail(max(2, args.ultimos)).reset_index(drop=True)

    print("=" * 118)
    print(f"SCORE {classe.spec.nome.upper()} · {fonte} · {len(df)} concursos")
    print(
        f"limiar={perfil.limiar}/{perfil.maximo} pts · "
        f"aderência histórica={perfil.aderencia}% · amostra={perfil.amostra}"
    )
    print("=" * 118)
    cabecalho = (
        f"{'CONC':>6} {'DATA':>10} {'DEZENAS':<30} {'PADRÃO':<14} "
        f"{'SOMA':>5} {'P/I':>5} {'PRI':>3} {'QUA':>3} {'REP':>3} {'SCORE':>5}  STATUS"
    )
    print(cabecalho)
    print("-" * 118)
    for indice in range(1, len(registros)):
        anterior = [int(d) for d in registros.loc[indice - 1, "dezenas"]]
        atual = [int(d) for d in registros.loc[indice, "dezenas"]]
        resultado = perfil.avaliar(atual, anterior)
        m = resultado["metricas"]
        dezenas = " ".join(f"{d:02d}" for d in atual)
        if len(dezenas) > 30:
            dezenas = dezenas[:27] + "..."
        print(
            f"{int(registros.loc[indice, 'concurso']):>6} "
            f"{str(registros.loc[indice, 'data']):>10} {dezenas:<30} "
            f"{m['padrao_linhas']:<14} {m['soma']:>5} "
            f"{m['pares']}/{qtd - m['pares']:<3} {m['primos']:>3} "
            f"{m['quadrantes']:>3} {m['repeticao']:>3} "
            f"{resultado['score']:>5}  {resultado['status']}"
        )
    print("-" * 118)
    return 0


def acao_demo(args: argparse.Namespace) -> int:
    chaves = [args.loteria] if args.loteria else [i["key"] for i in listar_loterias()]
    filtros = filtros_do_cli(args)
    saida: dict[str, Any] = {"modalidades": {}, "falhas": []}
    falar = (lambda *a, **k: None) if args.json else print

    falar("=" * 78)
    falar("GERADOR DE JOGOS — LOTERIAS CAIXA · DEMONSTRAÇÃO DE INTEGRAÇÃO")
    falar("=" * 78)

    for key in chaves:
        classe = get_loteria(key)
        spec = classe.spec
        posicional = spec.tipo == "posicional"
        historico, fonte = historico_de(key, args.db, args.offline)
        concursos = 0 if historico is None else len(historico)

        titulo_qtd = (
            f"{spec.sorteadas} dígitos (1 por coluna)"
            if posicional
            else f"{spec.sorteadas} dezenas"
        )
        falar(f"\n{spec.nome.upper()}  ·  {titulo_qtd}  ·  "
              f"universo {'0-9' if posicional else f'1-{spec.universo}'}  ·  "
              f"histórico: {concursos} concursos ({fonte})")

        config = LotteryConfig(
            qtd_jogos=args.jogos,
            dezenas_por_jogo=args.dezenas,
            filtros=filtros,
            dezenas_fixas=list(args.fixas or []),
            dezenas_excluidas=list(args.excluidas or []),
            repetidas_concurso_anterior=args.repetidas,
            contaminacao_maxima=args.contaminacao,
            max_tentativas=200_000,
            seed=args.seed,
        )
        registro: dict[str, Any] = {"fonte": fonte, "concursos": concursos}

        try:
            sem_restricoes_historico = not (
                args.fixas or args.excluidas
                or args.repetidas is not None or args.contaminacao is not None
            )
            config.padroes_linha = padroes_do_cli(
                args,
                spec,
                historico,
                int(args.dezenas or spec.qtd_padrao),
                permite_auto=sem_restricoes_historico,
            )
            loteria = criar(key, config=config, historico=historico)
            if args.score_min is not None:
                loteria.config.score_minimo = int(args.score_min)
            elif not args.sem_score and not (
                config.dezenas_fixas
                or config.dezenas_excluidas
                or config.repetidas_concurso_anterior is not None
                or config.contaminacao_maxima is not None
            ):
                # Score automático só sem restrições de histórico, que já
                # estreitam bastante o universo de candidatos.
                loteria.config.score_minimo = int(loteria.perfil_score.limiar)
            jogos = loteria.gerar()
        except (ValidacaoError, RuntimeError) as exc:
            falar(f"  FALHA: {exc}")
            saida["falhas"].append(f"{spec.nome}: {exc}")
            saida["modalidades"][key] = registro | {"erro": str(exc)}
            continue

        problemas = verificar(loteria, jogos, config)
        tabela_padroes = loteria.padroes_frequentes
        if config.padroes_linha:
            por_padrao = {item["padrao"]: item["percentual"] for item in tabela_padroes}
            resumo = " · ".join(
                f"{padrao} ({por_padrao.get(padrao, 0.0):.1f}%)"
                for padrao in config.padroes_linha
            )
            falar(
                f"  padrões permitidos: {resumo} · "
                f"cobertura histórica {loteria.padroes_cobertura:.1f}%"
            )
        largura = min(74, max((len(formatar(j, posicional)) for j in jogos), default=10))
        for jogo in jogos:
            analise = loteria.analisar(jogo)
            score = loteria.pontuar(jogo)
            texto = formatar(jogo, posicional)
            if len(texto) > largura:
                partes = texto.split(" ")
                linhas, atual = [], ""
                for parte in partes:
                    if len(atual) + len(parte) + 1 > largura:
                        linhas.append(atual)
                        atual = parte
                    else:
                        atual = f"{atual} {parte}".strip()
                linhas.append(atual)
                texto = ("\n" + " " * 4).join(linhas)
            falar(
                f"  {texto:<{largura}}  soma={analise['soma']:>4} "
                f"pares={analise['pares']:>2} primos={analise['primos']:>2} "
                f"rep={analise['repetidas_ultimo']:>2} "
                f"{'padrao=' + loteria.padrao_linhas(jogo) + ' ' if not posicional else ''}"
                f"score={score['score']:>3}"
            )
        falar(f"  → {len(jogos)}/{config.qtd_jogos} jogos válidos · "
              f"{'OK' if not problemas else 'PROBLEMAS'}")
        for problema in problemas:
            falar(f"    - {problema}")
        if problemas:
            saida["falhas"].extend(f"{spec.nome}: {p}" for p in problemas)

        # cenário 2: dezenas fixas/excluídas + repetição + contaminação
        restricoes: dict[str, Any] | None = None
        if not args.sem_restricoes and not filtros.ativo():
            cfg2 = config_restricoes(spec, args.seed, historico)
            try:
                loteria2 = criar(key, config=cfg2, historico=historico)
                jogos2 = loteria2.gerar()
                problemas2 = verificar(loteria2, jogos2, cfg2)
                detalhe = (
                    f"fixas={cfg2.dezenas_fixas} excluídas={cfg2.dezenas_excluidas} "
                    f"repetidas={cfg2.repetidas_concurso_anterior} "
                    f"contaminação≤{cfg2.contaminacao_maxima}"
                )
                falar(f"  → restrições ({detalhe}): "
                      f"{'OK' if not problemas2 else 'PROBLEMAS'}  "
                      f"[{formatar(jogos2[0], posicional)}]")
                for problema in problemas2:
                    falar(f"    - {problema}")
                if problemas2:
                    saida["falhas"].extend(
                        f"{spec.nome} (restrições): {p}" for p in problemas2
                    )
                restricoes = {
                    "fixas": cfg2.dezenas_fixas,
                    "excluidas": cfg2.dezenas_excluidas,
                    "repetidas": cfg2.repetidas_concurso_anterior,
                    "contaminacao_maxima": cfg2.contaminacao_maxima,
                    "jogos": jogos2,
                    "problemas": problemas2,
                }
            except (ValidacaoError, RuntimeError) as exc:
                falar(f"  → restrições: FALHA: {exc}")
                saida["falhas"].append(f"{spec.nome} (restrições): {exc}")
                restricoes = {"erro": str(exc)}

        registro.update(
            {
                "jogos": jogos,
                "problemas": problemas,
                "soma": [loteria.analisar(j)["soma"] for j in jogos],
                "scores": [loteria.pontuar(j)["score"] for j in jogos],
                "score_limiar": loteria.score_minimo,
                "score_aderencia": loteria.perfil_score.aderencia,
                "padroes": list(config.padroes_linha or []),
                "padroes_cobertura": (
                    loteria.padroes_cobertura if config.padroes_linha else None
                ),
                "padroes_tabela": tabela_padroes,
            }
        )
        if restricoes is not None:
            registro["restricoes"] = restricoes
        saida["modalidades"][key] = registro

    total = len(chaves)
    falhas = saida["falhas"]
    falar("\n" + "=" * 78)
    if falhas:
        falar(f"RESULTADO: {total - len({f.split(':')[0] for f in falhas})}/{total} "
              f"modalidades OK · {len(falhas)} falha(s)")
        for falha in falhas:
            falar(f"  - {falha}")
    else:
        falar(f"RESULTADO: {total}/{total} modalidades OK · "
              f"{sum(len(m.get('jogos', [])) for m in saida['modalidades'].values())} "
              f"jogos validados")
    falar("=" * 78)

    if args.json:
        print(json.dumps(saida, ensure_ascii=False, indent=2))
    return 0 if not falhas else 1


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def montar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="Gerador de jogos das Loterias Caixa (validação + filtros).",
    )
    p.add_argument("--loteria", help="chave da modalidade (padrão: todas)")
    p.add_argument("--jogos", type=int, default=3, help="jogos por modalidade (padrão: 3)")
    p.add_argument("--dezenas", type=int, default=None,
                   help="dezenas por jogo (respeita a faixa oficial)")
    p.add_argument("--seed", type=int, default=42, help="semente do sorteio")
    p.add_argument("--offline", action="store_true",
                   help="não usa o SQLite; histórico sintético")
    p.add_argument("--db", type=Path, default=DEFAULT_DB, help="caminho do SQLite")
    p.add_argument("--atualizar", action="store_true", help="atualiza o histórico (ETL)")
    p.add_argument("--completo", action="store_true",
                   help="com --atualizar: preenche todos os concursos que faltam (backfill)")
    p.add_argument("--maximo", type=int, default=None,
                   help="com --atualizar: máximo de concursos baixados por modalidade")
    p.add_argument("--historico-dir", type=Path, default=None,
                   help="pasta dos arquivos .jsonl (padrão: data/historico)")
    p.add_argument("--regras", action="store_true", help="mostra as regras oficiais")
    p.add_argument("--json", action="store_true", help="imprime o resultado em JSON")
    p.add_argument("--sem-restricoes", action="store_true",
                   help="pula o cenário 2 (fixas/excluídas/repetição)")
    p.add_argument("--score", action="store_true",
                   help="tabela de score dos últimos concursos (exige --loteria)")
    p.add_argument("--score-min", type=int, dest="score_min", default=None,
                   help="score mínimo aceito na geração (padrão: limiar da modalidade)")
    p.add_argument("--sem-score", action="store_true",
                   help="gera sem aplicar o filtro de score")
    p.add_argument("--ultimos", type=int, default=10,
                   help="linhas da tabela --score (padrão: 10)")
    p.add_argument("--padroes", type=str, default=None,
                   help="filtros por padrão de linha: 'top3', 'top5' ou lista "
                        "ex.: 2-1-1-1,1-1-1-1-1,2-2-1")
    p.add_argument("--sem-padroes", action="store_true",
                   help="gera sem filtrar pelos padrões de linha")

    f = p.add_argument_group("filtros quantitativos (faixa min-max)")
    f.add_argument("--pares", type=_faixa)
    f.add_argument("--impares", type=_faixa)
    f.add_argument("--primos", type=_faixa)
    f.add_argument("--moldura", type=_faixa)
    f.add_argument("--miolo", type=_faixa)
    f.add_argument("--soma", type=_faixa)
    f.add_argument("--quadrante-min", type=int, dest="quadrante_min")
    f.add_argument("--quadrante-max", type=int, dest="quadrante_max")

    g = p.add_argument_group("restrições de histórico")
    g.add_argument("--fixas", type=_lista, help="dezenas obrigatórias, ex. 4,7,23")
    g.add_argument("--excluidas", type=_lista, help="dezenas proibidas, ex. 1,60")
    g.add_argument("--repetidas", type=int,
                   help="quantidade exata de dezenas repetidas do último concurso")
    g.add_argument("--contaminacao", type=int,
                   help="sobreposição máxima com qualquer concurso do histórico")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    _utf8()
    import logging

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = montar_parser().parse_args(argv)
    if args.jogos < 1:
        print("erro: --jogos deve ser >= 1")
        return 2
    try:
        if args.regras:
            return acao_regras()
        if args.atualizar:
            return acao_atualizar(
                args.db, args.offline, completo=args.completo,
                maximo=args.maximo, diretorio_historico=args.historico_dir,
            )
        if args.score:
            return acao_score(args)
        return acao_demo(args)
    except KeyError as exc:
        print(f"erro: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
