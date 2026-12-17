"""Testes do front-end puro (``dashboard/gerador.js``) e paridade com o Python."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from src.core import calendario, scoring
from src.loterias.registry import get_loteria

RAIZ = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node não encontrado")


def test_suite_node_do_gerador():
    r = subprocess.run(
        [NODE, "--test", str(RAIZ / "tests" / "js" / "gerador.test.cjs")],
        capture_output=True, text=True, cwd=RAIZ, timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_suite_node_da_conferencia():
    r = subprocess.run(
        [NODE, "--test", str(RAIZ / "tests" / "js" / "conferencia.test.cjs")],
        capture_output=True, text=True, cwd=RAIZ, timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def _jogos(spec, tamanho, quantidade, semente):
    rng = random.Random(semente)
    jogos = []
    for _ in range(quantidade):
        if spec.tipo == "posicional":
            atual = [rng.randrange(spec.universo) for _ in range(tamanho)]
            anterior = [rng.randrange(spec.universo) for _ in range(tamanho)]
        else:
            base = range(spec.inicio, spec.inicio + spec.universo)
            atual = sorted(rng.sample(base, tamanho))
            anterior = sorted(rng.sample(base, spec.sorteadas))
        jogos.append({"dezenas": atual, "anterior": anterior})
    return jogos


@pytest.mark.parametrize(
    "chave,tamanho",
    [
        ("mega-sena", 6), ("mega-sena", 9), ("lotofacil", 15), ("quina", 5),
        ("lotomania", 20), ("lotomania", 50), ("dia-de-sorte", 7),
        ("dupla-sena", 6), ("super-sete", 7),
    ],
)
def test_pontuacao_js_igual_python(chave, tamanho):
    spec = get_loteria(chave).spec
    perfil = scoring.calibrar(spec, None, qtd=tamanho)
    jogos = _jogos(spec, tamanho, 300, semente=sum(map(ord, chave)) * 100 + tamanho)
    r = subprocess.run(
        [NODE, str(RAIZ / "tests" / "js" / "paridade.cjs")],
        input=json.dumps({"perfil": perfil.como_dict(), "jogos": jogos}),
        capture_output=True, text=True, cwd=RAIZ, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    saida = json.loads(r.stdout)
    for jogo, js in zip(jogos, saida):
        py = perfil.avaliar(jogo["dezenas"], jogo["anterior"])
        assert js["score"] == py["score"], (jogo, js, py["status"])
        assert js["aprovado"] == py["aprovado"], (jogo, js, py["status"])
        assert js["status"] == py["status"], (jogo, js, py["status"])


def test_calendario_js_igual_python():
    cenarios = [
        {"chave": "mega-sena", "n": 3099, "d": "2026-12-15", "agora": "2026-12-20T14:00:00-03:00", "proximo": {"n": 3100, "d": "2027-01-01"}, "remoto": None},
        {"chave": "quina", "n": 7188, "d": "2026-12-16", "agora": "2026-12-17T14:00:00-03:00", "proximo": None, "remoto": None},
        {"chave": "quina", "n": 7188, "d": "2026-12-16", "agora": "2026-12-17T21:30:00-03:00", "proximo": None, "remoto": None},
        {"chave": "quina", "n": 7188, "d": "2026-12-16", "agora": "2026-12-17T23:00:00-03:00", "proximo": None, "remoto": None},
        {"chave": "quina", "n": 7186, "d": "2026-12-14", "agora": "2026-12-17T10:00:00-03:00", "proximo": None, "remoto": None},
        {"chave": "lotofacil", "n": 3858, "d": "2026-12-18", "agora": "2026-12-20T15:00:00-03:00", "proximo": None, "remoto": None},
        {"chave": "super-sete", "n": 934, "d": "2026-12-14", "agora": "2026-12-18T10:00:00-03:00", "proximo": None, "remoto": None},
        {"chave": "dia-de-sorte", "n": 1374, "d": "2026-12-16", "agora": "2026-12-17T19:00:00-03:00", "proximo": None, "remoto": {"n": 1375, "d": "2026-12-17"}},
    ]
    script = (
        "const C = require('./dashboard/conferencia.js');"
        "const casos = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "const out = casos.map(c => C.avaliarAtualizacao("
        "  { chave: c.chave, ultimo: { n: c.n, d: c.d }, proximo: c.proximo },"
        "  { agora: c.agora, remoto: c.remoto ? { ultimo: c.remoto } : null }"
        "));"
        "process.stdout.write(JSON.stringify(out));"
    )
    r = subprocess.run(
        [NODE, "-e", script],
        input=json.dumps(cenarios),
        capture_output=True, text=True, cwd=RAIZ, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    js_res = json.loads(r.stdout)
    for c, js in zip(cenarios, js_res):
        py = calendario.avaliar_atualizacao(
            c["chave"], c["n"], c["d"], agora=c["agora"], proximo=c["proximo"], ultimo_remoto=c["remoto"]
        )
        assert js["status"] == py["status"], (c, js, py)
        assert js["ehUltimo"] == py["eh_ultimo"], (c, js, py)
        assert js["diasDefasado"] == py["dias_defasado"], (c, js, py)
        assert js["sorteiosPendentes"] == py["sorteios_pendentes"], (c, js, py)
        assert js["datasEsperadas"] == py["datas_esperadas"], (c, js, py)
        assert js["proximo"] == py["proximo"], (c, js, py)
