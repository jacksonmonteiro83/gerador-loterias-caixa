from src.etl.scraper import normalizar_resposta
from src.etl.base_externa import converter
from src.etl.validacao import filtrar_validos
from src.loterias import get_loteria

DZ = ["08", "10", "13", "26", "40", "43", "04", "09", "15", "18", "28", "49"]


def test_scraper_pega_primeiro_sorteio():
    r = normalizar_resposta({"numero": 3036, "listaDezenas": DZ, "dataApuracao": "01/11/2026"}, "dupla-sena")
    assert r["dezenas"] == [8, 10, 13, 26, 40, 43]


def test_base_externa_pega_primeiro_sorteio():
    out = converter("dupla-sena", {"1": {"numero": 3036, "data": "2026-11-01", "dezenas": DZ}})
    assert out[0]["z"] == [8, 10, 13, 26, 40, 43]


def test_filtrar_validos():
    spec = get_loteria("dupla-sena").spec
    ok, ruim = filtrar_validos(spec, [{"n": 1, "d": None, "z": [1, 2, 3, 4, 5, 6]}, {"n": 2, "d": None, "z": [1, 2, 3, 4, 5]}], 6)
    assert [r["n"] for r in ok] == [1] and [r["n"] for r in ruim] == [2]
