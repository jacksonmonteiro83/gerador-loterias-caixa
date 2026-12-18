"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("../../dashboard/gerador.js");

const megaInfo = () => ({
  min: 1, max: 60, sorteadas: 6, aposta_min: 6, posicional: false,
  padroes_top3: ["2-2-1-1", "2-1-1-1-1", "3-1-1-1"],
  perfil: null,
});

function sequencia(valores) {
  let i = 0;
  return () => valores[i++ % valores.length];
}

test("inteiro rejeita a faixa viesada do módulo (sem viés)", () => {
  // max=3: 2^32 = 3*1431655765 + 1 -> o único valor rejeitado é 4294967295
  const uint32 = sequencia([4294967295, 7]);
  assert.equal(G.inteiro(3, uint32), 7 % 3);
});

test("inteiro valida argumentos", () => {
  assert.throws(() => G.inteiro(0), RangeError);
  assert.throws(() => G.inteiro(1.5), RangeError);
});

test("inteiro é uniforme (qui-quadrado, 10 faces, 200k lançamentos)", () => {
  const n = 200000, faces = 10, cont = new Array(faces).fill(0);
  for (let i = 0; i < n; i++) cont[G.inteiro(faces)]++;
  const esperado = n / faces;
  const qui2 = cont.reduce((s, o) => s + (o - esperado) ** 2 / esperado, 0);
  // gl = 9; p = 0.0001 -> 33.7. Falha espúria ~1e-4.
  assert.ok(qui2 < 33.7, `qui2=${qui2}`);
});

test("amostra devolve k distintos e cada dezena entra com prob. k/N", () => {
  const lista = Array.from({ length: 60 }, (_, i) => i + 1);
  const cont = new Array(61).fill(0);
  const n = 30000;
  for (let i = 0; i < n; i++) {
    const a = G.amostra(lista, 6);
    assert.equal(new Set(a).size, 6);
    for (const d of a) cont[d]++;
  }
  const p = 6 / 60, esperado = n * p, dp = Math.sqrt(n * p * (1 - p));
  for (let d = 1; d <= 60; d++) assert.ok(Math.abs(cont[d] - esperado) < 5 * dp, `dezena ${d}`);
});

test("gerarJogos: jogos distintos, ordenados e dentro do universo", () => {
  const { jogos } = G.gerarJogos(megaInfo(), 20, { estrategia: "aleatorio" });
  assert.equal(new Set(jogos.map((j) => j.dezenas.join(","))).size, 20);
  for (const { dezenas } of jogos) {
    assert.equal(dezenas.length, 6);
    assert.deepEqual([...dezenas].sort((a, b) => a - b), dezenas);
    assert.ok(dezenas.every((d) => d >= 1 && d <= 60));
  }
});

test("estratégia padrões: só devolve padrões do top 3", () => {
  const info = megaInfo();
  const perfil = { posicional: false, inicio: 1, colunas: 10 };
  const { jogos, esgotou } = G.gerarJogos(info, 50, { estrategia: "padroes", perfil });
  assert.equal(esgotou, false);
  for (const { dezenas } of jogos) {
    assert.ok(info.padroes_top3.includes(G.padraoLinhas(perfil, dezenas)));
  }
});

test("evitar datas respeita o teto de dezenas <= 31", () => {
  const info = megaInfo();
  assert.equal(G.limiteDatas(info, 6), 3);
  const { jogos } = G.gerarJogos(info, 100, { evitarDatas: true });
  for (const { dezenas } of jogos) assert.ok(G.indicePopularidade(dezenas) <= 3);
});

test("evitar datas não se aplica a universos <= 31 nem à Super Sete", () => {
  assert.equal(G.elegivelEvitarDatas({ min: 1, max: 25, posicional: false }), false);
  assert.equal(G.elegivelEvitarDatas({ min: 0, max: 9, posicional: true }), false);
  assert.equal(G.elegivelEvitarDatas({ min: 1, max: 60, posicional: false }), true);
});

test("filtro impossível esgota as tentativas e sinaliza", () => {
  const info = megaInfo();
  const perfil = {
    posicional: false, inicio: 1, colunas: 10, universo: 60, limiar: 100, maximo: 140,
    corte: { soma: [0, 0], primeiro: 1, ultimo: 1, amplitude: 0, max_linha: 1, quadrantes: 0, consecutivos: 0, repeticao: 0 },
    ideal: {}, ok: {}, criterios: [],
  };
  const r = G.gerarJogo(info, { estrategia: "aprovado", perfil });
  assert.equal(r.esgotou, true);
  assert.equal(r.tentativas, G.MAX_TENTATIVAS);
});

test("umEm: probabilidade exata do prêmio máximo", () => {
  assert.equal(G.umEm({ min: 1, max: 60, sorteadas: 6 }, 6), 50063860n);
  assert.equal(G.umEm({ min: 1, max: 60, sorteadas: 6 }, 7), 7151980n);
  assert.equal(G.umEm({ min: 1, max: 25, sorteadas: 15 }, 15), 3268760n);
  assert.equal(G.umEm({ min: 0, max: 9, sorteadas: 7, posicional: true }, 7), 10000000n);
  assert.equal(G.combinacoes(5, 2), 10n);
});

const megaRep = () => ({ ...megaInfo(), chave: "mega-sena", filtro_repetidas: true });
const anteriorMega = [5, 10, 15, 20, 25, 30];

test("repetidas: 0, 1 e 0-1 respeitam a contagem em relação ao concurso anterior", () => {
  for (const [opcao, aceitas] of [["0", [0]], ["1", [1]], ["0-1", [0, 1]]]) {
    const { jogos, esgotou } = G.gerarJogos(megaRep(), 60, { estrategia: "aleatorio", repetidas: opcao, anterior: anteriorMega });
    assert.equal(esgotou, false);
    for (const { dezenas } of jogos) {
      assert.ok(aceitas.includes(G.repetidasDoAnterior(dezenas, anteriorMega)), `${opcao}: ${dezenas}`);
    }
  }
});

test("repetidas: 'aleatorio' ou vazio não restringe e contagem fora da faixa é ignorada", () => {
  const livre = G.gerarJogos(megaRep(), 200, { repetidas: "aleatorio", anterior: anteriorMega });
  const cont = new Set(livre.jogos.map((j) => G.repetidasDoAnterior(j.dezenas, anteriorMega)));
  assert.ok(cont.size > 2, "sem filtro deve aparecer variedade de contagens");
  const livreVazio = G.gerarJogos(megaRep(), 200, { repetidas: "", anterior: anteriorMega });
  const contVazio = new Set(livreVazio.jogos.map((j) => G.repetidasDoAnterior(j.dezenas, anteriorMega)));
  assert.ok(contVazio.size > 2, "vazio deve manter sorteio livre");
  const lotofacil = { ...megaInfo(), max: 25, sorteadas: 15, aposta_min: 15, padroes_top3: [] };
  const antLoto = Array.from({ length: 15 }, (_, i) => i + 1);
  const r = G.gerarJogos(lotofacil, 30, { repetidas: "0", anterior: antLoto });
  assert.equal(r.esgotou, false);
  assert.ok(r.jogos.every((j) => G.repetidasDoAnterior(j.dezenas, antLoto) >= 5));
});

test("repetidas: com o filtro, a distribuição é a hipergeométrica condicionada (uniforme no conjunto aceito)", () => {
  // P(1 | 0 ou 1) = P(1)/(P(0)+P(1)); H(60,6,6): P0 = C(54,6)/C(60,6), P1 = 6*C(54,5)/C(60,6)
  const C = (n, k) => Number(G.combinacoes(n, k));
  const p0 = C(54, 6), p1 = 6 * C(54, 5), esperado = p1 / (p0 + p1);
  const n = 20000;
  const { jogos } = G.gerarJogos(megaRep(), n, { repetidas: "0-1", anterior: anteriorMega });
  // gerarJogos deduplica jogos: o viés é desprezível frente a 50 milhões de combinações
  const uns = jogos.filter((j) => G.repetidasDoAnterior(j.dezenas, anteriorMega) === 1).length / n;
  assert.ok(Math.abs(uns - esperado) < 0.02, `obs ${uns.toFixed(3)} esp ${esperado.toFixed(3)}`);
});

test("elegivelRepetidas: disponível para todas as modalidades válidas, incluindo posicional", () => {
  assert.equal(G.elegivelRepetidas(megaRep()), true);
  assert.equal(G.elegivelRepetidas(megaInfo()), true);
  assert.equal(G.elegivelRepetidas({ ...megaRep(), posicional: true }), true);
  assert.equal(G.elegivelRepetidas(null), false);
});

test("repetidas na Timemania: jogo de 10 dezenas contra o sorteio de 7", () => {
  const info = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false, chave: "timemania", filtro_repetidas: true, padroes_top3: [], perfil: null };
  const anterior = [2, 11, 12, 23, 31, 65, 67];
  for (const opcao of ["0", "1", "0-1"]) {
    const aceitas = G.repetidasAceitas(opcao);
    const { jogos, esgotou } = G.gerarJogos(info, 40, { repetidas: opcao, anterior, tamanho: 10 });
    assert.equal(esgotou, false);
    for (const { dezenas } of jogos) {
      assert.equal(dezenas.length, 10);
      assert.ok(aceitas.includes(G.repetidasDoAnterior(dezenas, anterior)), `${opcao}: ${dezenas}`);
    }
  }
});

test("motor Timemania: todo jogo gerado passa nos bloqueios e no limiar (10 dezenas)", () => {
  const info = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false, chave: "timemania", filtro_repetidas: true, padroes_top3: [], perfil: null };
  const anterior = [3, 4, 6, 22, 51, 71, 79];
  const motor = G.motorTimemania;
  for (const repetidas of ["aleatorio", "0", "1"]) {
    const { jogos, esgotou } = G.gerarJogos(info, 60, { estrategia: "timemania", repetidas, anterior, tamanho: 10 });
    assert.equal(esgotou, false);
    for (const { dezenas } of jogos) {
      const r = motor.validarJogo10(dezenas, anterior);
      assert.equal(r.all, true, dezenas.join(","));
      assert.ok(r.score >= motor.THRESHOLD_10);
      assert.ok(r.rep_anterior <= 1);
      if (repetidas !== "aleatorio") assert.equal(r.rep_anterior, Number(repetidas));
    }
  }
});

test("motor Timemania: combina com 'evitar datas' e só vale para a Timemania", () => {
  const info = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false, chave: "timemania", filtro_repetidas: true, padroes_top3: [], perfil: null };
  const anterior = [3, 4, 6, 22, 51, 71, 79];
  const { jogos, esgotou } = G.gerarJogos(info, 30, { estrategia: "timemania", evitarDatas: true, anterior, tamanho: 10 });
  assert.equal(esgotou, false);
  const teto = G.limiteDatas(info, 10);
  for (const { dezenas } of jogos) {
    assert.ok(G.indicePopularidade(dezenas) <= teto);
    assert.equal(G.motorTimemania.validarJogo10(dezenas, anterior).all, true);
  }
  assert.equal(G.elegivelMotorTimemania({ ...info, chave: "mega-sena" }, 10), false);
  assert.equal(G.elegivelMotorTimemania(info, 7), false);
  assert.equal(G.elegivelMotorTimemania(info, 10), true);
});

test("escolherMelhor: maior score; empate -> menor rep_anterior; depois mais quadrantes", () => {
  const T = G.motorTimemania;
  const anterior = [3, 4, 6, 22, 51, 71, 79];
  // gera candidatos aprovados e confere contra um cálculo independente
  const info = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false, chave: "timemania", padroes_top3: [], perfil: null };
  for (let rodada = 0; rodada < 50; rodada++) {
    const cands = [];
    while (cands.length < 5) {
      const d = G.amostra(Array.from({ length: 80 }, (_, i) => i + 1), 10).sort((a, b) => a - b);
      if (T.validarJogo10(d, anterior).all) cands.push(d);
    }
    const escolhido = G.escolherMelhor(cands, anterior);
    const chave = (d) => {
      const r = T.validarJogo10(d, anterior);
      return [r.score, -r.rep_anterior, new Set(d.map((n) => T.mapearQuadrante(n))).size];
    };
    const melhor = cands.map(chave).sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]).pop();
    assert.deepEqual(chave(escolhido), melhor);
  }
});

test("best-of-5: score médio entregue supera o do primeiro aprovado e todo jogo continua aprovado", () => {
  const info = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false, chave: "timemania", padroes_top3: [], perfil: null };
  const anterior = [3, 4, 6, 22, 51, 71, 79];
  const media = (melhorDe) => {
    const { jogos, esgotou } = G.gerarJogos(info, 600, { estrategia: "timemania", anterior, tamanho: 10, melhorDe });
    assert.equal(esgotou, false);
    return jogos.reduce((s, j) => {
      const r = G.motorTimemania.validarJogo10(j.dezenas, anterior);
      assert.equal(r.all, true);
      return s + r.score;
    }, 0) / jogos.length;
  };
  const um = media(1), cinco = media(5);
  assert.ok(cinco > um + 8, `best-of-5 ${cinco.toFixed(1)} vs primeiro aprovado ${um.toFixed(1)}`);
});

test("repetidas na Lotomania (50 dezenas vs 20 do sorteio anterior) e modo posicional", () => {
  const lotomania = {
    min: 1, max: 100, sorteadas: 20, aposta_min: 50, posicional: false,
    chave: "lotomania", filtro_repetidas: false, padroes_top3: [], perfil: null,
  };
  const anterior = [4, 7, 15, 17, 19, 27, 29, 31, 32, 39, 43, 44, 47, 48, 55, 63, 79, 86, 96, 99];
  const { jogos } = G.gerarJogos(lotomania, 5, { estrategia: "aleatorio", anterior, tamanho: 50 });
  const setAnt = new Set(anterior);
  for (const { dezenas } of jogos) {
    assert.equal(dezenas.length, 50);
    const qtd = G.repetidasDoAnterior(dezenas, anterior);
    const lista = G.dezenasRepetidasDoAnterior(dezenas, anterior);
    assert.equal(lista.length, qtd);
    assert.deepEqual(lista, [...lista].sort((a, b) => a - b));
    for (const d of lista) {
      assert.ok(dezenas.includes(d) && setAnt.has(d));
    }
  }
  assert.equal(G.repetidasDoAnterior([6, 8, 1, 0, 1, 9, 8], [6, 3, 1, 5, 1, 0, 8], true), 4);
  assert.equal(G.repetidasDoAnterior([6, 8, 1, 0, 1, 9, 8], [], true), 0);
});

test("faixaRepetidas: calcula mínimo e máximo corretos por modalidade", () => {
  assert.deepEqual(G.faixaRepetidas(megaInfo(), 6, anteriorMega), { min: 0, max: 6 });
  const lotofacil = { min: 1, max: 25, sorteadas: 15, aposta_min: 15, posicional: false };
  const antLoto = Array.from({ length: 15 }, (_, i) => i + 1);
  assert.deepEqual(G.faixaRepetidas(lotofacil, 15, antLoto), { min: 5, max: 15 });
  const lotomania = { min: 0, max: 99, sorteadas: 20, aposta_min: 50, posicional: false };
  const antMan = Array.from({ length: 20 }, (_, i) => i);
  assert.deepEqual(G.faixaRepetidas(lotomania, 50, antMan), { min: 0, max: 20 });
  const timemania = { min: 1, max: 80, sorteadas: 7, aposta_min: 10, posicional: false };
  assert.deepEqual(G.faixaRepetidas(timemania, 10, [1, 2, 3, 4, 5, 6, 7]), { min: 0, max: 7 });
  const superSete = { min: 0, max: 9, sorteadas: 7, aposta_min: 7, posicional: true };
  assert.deepEqual(G.faixaRepetidas(superSete, 7, [1, 2, 3, 4, 5, 6, 7]), { min: 0, max: 7 });
  assert.equal(G.faixaRepetidas(megaInfo(), 6, []), null);
});

test("gerarJogos: aceita quantidade exata de repetidas em Lotomania, Lotofácil, Mega-Sena e Super Sete", () => {
  const lotomania = { min: 0, max: 99, sorteadas: 20, aposta_min: 50, posicional: false, padroes_top3: [], perfil: null };
  const antMan = [0, 3, 7, 11, 14, 19, 23, 28, 31, 35, 42, 46, 53, 58, 61, 67, 74, 82, 88, 95];
  for (const alvo of ["12", "0"]) {
    const { jogos, esgotou } = G.gerarJogos(lotomania, 5, { estrategia: "aleatorio", repetidas: alvo, anterior: antMan, tamanho: 50 });
    assert.equal(esgotou, false);
    assert.equal(jogos.length, 5);
    for (const { dezenas } of jogos) {
      assert.equal(dezenas.length, 50);
      assert.equal(G.repetidasDoAnterior(dezenas, antMan), Number(alvo));
    }
  }

  const lotofacil = { min: 1, max: 25, sorteadas: 15, aposta_min: 15, posicional: false, padroes_top3: [], perfil: null };
  const antLoto = [1, 2, 3, 5, 7, 9, 10, 12, 13, 15, 17, 19, 21, 23, 25];
  for (const alvo of ["5", "11"]) {
    const { jogos, esgotou } = G.gerarJogos(lotofacil, 5, { estrategia: "aleatorio", repetidas: alvo, anterior: antLoto, tamanho: 15 });
    assert.equal(esgotou, false);
    assert.equal(jogos.length, 5);
    for (const { dezenas } of jogos) {
      assert.equal(dezenas.length, 15);
      assert.equal(G.repetidasDoAnterior(dezenas, antLoto), Number(alvo));
    }
  }

  const res3 = G.gerarJogos(megaInfo(), 10, { estrategia: "aleatorio", repetidas: "3", anterior: anteriorMega });
  assert.equal(res3.esgotou, false);
  for (const { dezenas } of res3.jogos) {
    assert.equal(G.repetidasDoAnterior(dezenas, anteriorMega), 3);
  }

  // Caso único: pedir 6 repetidas na Mega-Sena só possui 1 combinação possível
  const res6 = G.gerarJogos(megaInfo(), 5, { estrategia: "aleatorio", repetidas: "6", anterior: anteriorMega });
  assert.equal(res6.esgotou, true);
  assert.equal(res6.jogos.length, 1);
  assert.deepEqual(res6.jogos[0].dezenas, anteriorMega);

  const superSete = { min: 0, max: 9, sorteadas: 7, aposta_min: 7, posicional: true, padroes_top3: [], perfil: null };
  const antS7 = [6, 3, 1, 5, 1, 0, 8];
  const resS7 = G.gerarJogos(superSete, 10, { estrategia: "aleatorio", repetidas: "3", anterior: antS7, tamanho: 7 });
  assert.equal(resS7.esgotou, false);
  assert.equal(resS7.jogos.length, 10);
  for (const { dezenas } of resS7.jogos) {
    assert.equal(dezenas.length, 7);
    assert.equal(G.repetidasDoAnterior(dezenas, antS7, true), 3);
    assert.ok(dezenas.every((d) => Number.isInteger(d) && d >= 0 && d <= 9));
  }
});

test("sorteioComRepetidas: mantém uniformidade nas dezenas e colunas selecionadas", () => {
  const mega = megaInfo();
  const n = 6000;
  const freqAnt = new Map(anteriorMega.map((d) => [d, 0]));
  for (let i = 0; i < n; i++) {
    const j = G.sorteioComRepetidas(mega, 6, anteriorMega, 2);
    assert.equal(G.repetidasDoAnterior(j, anteriorMega), 2);
    for (const d of j) if (freqAnt.has(d)) freqAnt.set(d, freqAnt.get(d) + 1);
  }
  const esperadoMega = 2 / 6;
  for (const [d, c] of freqAnt) {
    const obs = c / n;
    assert.ok(Math.abs(obs - esperadoMega) < 0.03, `dezena ${d}: obs ${obs.toFixed(3)} esp ${esperadoMega.toFixed(3)}`);
  }

  const superSete = { min: 0, max: 9, sorteadas: 7, aposta_min: 7, posicional: true };
  const antS7 = [6, 3, 1, 5, 1, 0, 8];
  const acertosCol = Array(7).fill(0);
  const m = 7000;
  for (let i = 0; i < m; i++) {
    const j = G.sorteioComRepetidas(superSete, 7, antS7, 3);
    assert.equal(G.repetidasDoAnterior(j, antS7, true), 3);
    for (let col = 0; col < 7; col++) if (j[col] === antS7[col]) acertosCol[col] += 1;
  }
  const esperadoCol = 3 / 7;
  for (let col = 0; col < 7; col++) {
    const obs = acertosCol[col] / m;
    assert.ok(Math.abs(obs - esperadoCol) < 0.03, `col ${col}: obs ${obs.toFixed(3)} esp ${esperadoCol.toFixed(3)}`);
  }
});
