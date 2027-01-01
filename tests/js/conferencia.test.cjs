"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../dashboard/conferencia.js");
const G = require("../../dashboard/gerador.js");

const quinaInfo = () => ({
  chave: "quina",
  nome: "Quina",
  min: 1,
  max: 80,
  sorteadas: 5,
  aposta_min: 5,
  posicional: false,
  dias_sorteio: [0, 1, 2, 3, 4, 5],
  ultimo: { n: 7188, d: "2026-12-16", z: [1, 2, 14, 27, 50] },
  proximo: { n: 7189, d: "2026-12-17" },
});

test("avaliarAtualizacao: Mega da Virada com proximo explicito não acusa atraso", () => {
  const mega = {
    chave: "mega-sena",
    nome: "Mega-Sena",
    dias_sorteio: [0, 2, 4],
    ultimo: { n: 3099, d: "2026-12-15", z: [28, 30, 33, 43, 51, 57] },
    proximo: { n: 3100, d: "2027-01-01" },
  };
  const d = C.avaliarAtualizacao(mega, { agora: "2026-12-20T14:00:00-03:00" });
  assert.equal(d.status, "atualizado");
  assert.equal(d.ehUltimo, true);
  assert.equal(d.diasDefasado, 0);
  assert.deepEqual(d.proximo, { n: 3100, d: "2027-01-01" });
});

test("avaliarAtualizacao: detecta janela em_apuracao e defasagem após 22:15 BRT", () => {
  const q = quinaInfo();
  assert.equal(C.avaliarAtualizacao(q, { agora: "2026-12-17T14:00:00-03:00" }).status, "atualizado");
  assert.equal(C.avaliarAtualizacao(q, { agora: "2026-12-17T21:30:00-03:00" }).status, "em_apuracao");
  const def = C.avaliarAtualizacao(q, { agora: "2026-12-17T23:00:00-03:00" });
  assert.equal(def.status, "defasado");
  assert.equal(def.ehUltimo, false);
  assert.equal(def.sorteiosPendentes, 1);

  const def2 = C.avaliarAtualizacao(
    { ...q, ultimo: { n: 7186, d: "2026-12-14", z: [22, 23, 39, 41, 72] }, proximo: null },
    { agora: "2026-12-17T10:00:00-03:00" },
  );
  assert.equal(def2.status, "defasado");
  assert.equal(def2.diasDefasado, 2);
  assert.equal(def2.sorteiosPendentes, 2);
});

test("extrairSorteioDeTexto: suporta manchetes, colagem pura, Dupla Sena, Lotomania e Super Sete", () => {
  const q = quinaInfo();
  const rManchete = C.extrairSorteioDeTexto(
    q,
    "Quina 7189 hoje (17/12/2026): números sorteados 04 - 18 - 33 - 59 - 77.",
  );
  assert.equal(rManchete.n, 7189);
  assert.equal(rManchete.d, "2026-12-17");
  assert.deepEqual(rManchete.z, [4, 18, 33, 59, 77]);

  const rPuro = C.extrairSorteioDeTexto(q, "04, 18, 33, 59, 77", {
    concursoPadrao: 7189,
    dataPadrao: "2026-12-17",
  });
  assert.equal(rPuro.n, 7189);
  assert.deepEqual(rPuro.z, [4, 18, 33, 59, 77]);

  const ds = { chave: "dupla-sena", nome: "Dupla Sena", min: 1, max: 50, sorteadas: 6, posicional: false };
  const rDs = C.extrairSorteioDeTexto(
    ds,
    "Dupla Sena 3046 (18/12/2026): 1º sorteio: 02 - 11 - 19 - 25 - 38 - 44. 2º sorteio: 01 - 09 - 15 - 22 - 33 - 49.",
  );
  assert.deepEqual(rDs.z, [2, 11, 19, 25, 38, 44]);

  const ss = { chave: "super-sete", nome: "Super Sete", min: 0, max: 9, sorteadas: 7, posicional: true };
  const rSs = C.extrairSorteioDeTexto(
    ss,
    "Super Sete 936 (18/12/2026): coluna 1: 6 coluna 2: 8 coluna 3: 1 coluna 4: 0 coluna 5: 1 coluna 6: 9 coluna 7: 8",
  );
  assert.deepEqual(rSs.z, [6, 8, 1, 0, 1, 9, 8]);

  const rErro = C.extrairSorteioDeTexto(q, "04 18 33 59", { concursoPadrao: 7189 });
  assert.ok(rErro.erro);
  const rRep = C.extrairSorteioDeTexto(q, "04 04 33 59 77", { concursoPadrao: 7189 });
  assert.ok(rRep.erro);
});

test("aplicarConcursosExtras: atualiza hero, recentes, atraso, ultimos e alimenta gerador", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const base = JSON.parse(fs.readFileSync(path.join(__dirname, "../../dashboard/data/quina.json"), "utf8"));
  const ultimoN = base.ultimo.n;
  const novo = { n: ultimoN + 1, d: "2026-12-17", z: [4, 18, 33, 59, 77], origem: "teste" };
  const atualizado = C.aplicarConcursosExtras(base, [novo]);

  assert.equal(atualizado.ultimo.n, ultimoN + 1);
  assert.deepEqual(atualizado.ultimo.z, [4, 18, 33, 59, 77]);
  assert.equal(atualizado.n, base.n + 1);
  assert.equal(atualizado.recentes[atualizado.recentes.length - 1].n, ultimoN + 1);
  assert.equal(atualizado.atraso[4 - 1], 0);
  assert.equal(atualizado.atraso[77 - 1], 0);
  assert.equal(atualizado.contingencia.quantidade, 1);

  const gerado = G.gerarJogos(atualizado, 5, {
    estrategia: "aleatorio",
    repetidas: "1",
    anterior: atualizado.ultimo.z,
  });
  for (const j of gerado.jogos) {
    assert.equal(G.repetidasDoAnterior(j.dezenas, atualizado.ultimo.z), 1);
  }
});

test("consultarFontesOnline: busca fallback RSS do Google/Bing quando API falha", async () => {
  const q = {
    ...quinaInfo(),
    ultimo: { n: 7188, d: "2026-12-16", z: [1, 2, 14, 27, 50] },
    proximo: { n: 7189, d: "2026-12-17" },
  };
  const fakeFetch = async (url) => {
    if (url.includes("herokuapp.com")) {
      return { ok: false, status: 503 };
    }
    if (url.includes("api.rss2json.com")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          status: "ok",
          items: [
            {
              title: "Quina 7189: veja os números sorteados nesta quinta (17/12)",
              description: "Resultado da Quina concurso 7189 (17/12/2026): 04 - 18 - 33 - 59 - 77.",
              pubDate: "2026-12-17 22:10:00",
            },
          ],
        }),
      };
    }
    return { ok: false, status: 404 };
  };

  const res = await C.consultarFontesOnline(q, {
    fetch: fakeFetch,
    agora: "2026-12-18T10:00:00-03:00",
  });
  assert.equal(res.novosConcursos.length, 1);
  assert.equal(res.novosConcursos[0].n, 7189);
  assert.deepEqual(res.novosConcursos[0].z, [4, 18, 33, 59, 77]);
  assert.equal(res.diag.status, "defasado");
  const atualizado = { ...q, ultimo: res.novosConcursos[0], proximo: null };
  assert.equal(C.avaliarAtualizacao(atualizado, { agora: "2026-12-18T10:00:00-03:00" }).status, "atualizado");
});

test("linksBuscaNoticias gera links para Google, Google Notícias e portais", () => {
  const links = C.linksBuscaNoticias(quinaInfo(), 7189);
  assert.equal(links.length, 5);
  assert.ok(links[0].url.includes("google.com/search"));
  assert.ok(links[1].url.includes("news.google.com/search"));
  assert.ok(links.some((l) => l.url.includes("7189")));
});

test("avaliarAtualizacao: confirmação manual suprime defasagem até próximo sorteio e cede a remotoSupera", () => {
  const q = {
    ...quinaInfo(),
    ultimo: { n: 7199, d: "2026-12-30", z: [10, 41, 58, 67, 68] },
    proximo: null,
  };
  // Sem confirmação, 01/01/2027 acusa defasado por causa de 31/12/2026
  const semConf = C.avaliarAtualizacao(q, { agora: "2027-01-01T12:00:00-03:00" });
  assert.equal(semConf.status, "defasado");
  assert.equal(semConf.confirmadoManualmente, false);

  // Com confirmação feita em 01/01/2027 para #7199, fica atualizado
  const conf = { n: 7199, d: "2026-12-30", confirmadoEm: "2027-01-01" };
  const comConf = C.avaliarAtualizacao(q, { agora: "2027-01-01T12:00:00-03:00", confirmacao: conf });
  assert.equal(comConf.status, "atualizado");
  assert.equal(comConf.confirmadoManualmente, true);
  assert.equal(comConf.confirmadoEm, "2027-01-01");

  // Após o próximo sorteio regular (03/01/2027 domingo 23h) passar sem resultado, a confirmação expira
  const expirou = C.avaliarAtualizacao(q, { agora: "2027-01-03T23:00:00-03:00", confirmacao: conf });
  assert.equal(expirou.status, "defasado");
  assert.equal(expirou.confirmadoManualmente, false);

  // Se houver resultado remoto mais novo (#7200), remotoSupera prevalece
  const remoto = C.avaliarAtualizacao(q, {
    agora: "2027-01-01T12:00:00-03:00",
    confirmacao: conf,
    remoto: { ultimo: { n: 7200, d: "2027-01-01" } },
  });
  assert.equal(remoto.status, "defasado");
  assert.equal(remoto.remotoSupera, true);
  assert.equal(remoto.confirmadoManualmente, false);

  // Confirmação de concurso antigo (#7198) é ignorada
  const antiga = C.avaliarAtualizacao(q, {
    agora: "2027-01-01T12:00:00-03:00",
    confirmacao: { n: 7198, d: "2026-12-29", confirmadoEm: "2027-01-01" },
  });
  assert.equal(antiga.status, "defasado");
  assert.equal(antiga.confirmadoManualmente, false);
});

test("confirmação local: salva, carrega, limpa ao avançar concurso e ao desfazer", () => {
  const mapa = new Map();
  const original = globalThis.localStorage;
  globalThis.localStorage = {
    getItem: (k) => (mapa.has(k) ? mapa.get(k) : null),
    setItem: (k, v) => mapa.set(k, String(v)),
    removeItem: (k) => mapa.delete(k),
  };
  try {
    C.salvarConfirmacaoLocal("quina", { n: 7199, d: "2026-12-30", confirmadoEm: "2027-01-01" });
    const lida = C.carregarConfirmacaoLocal("quina", 7199);
    assert.deepEqual(lida, { n: 7199, d: "2026-12-30", confirmadoEm: "2027-01-01", proximoEsperado: null });

    // Se o concurso mais recente avançou para #7200, invalida e remove automaticamente
    assert.equal(C.carregarConfirmacaoLocal("quina", 7200), null);
    assert.equal(mapa.size, 0);

    C.salvarConfirmacaoLocal("quina", { n: 7199, d: "2026-12-30", confirmadoEm: "2027-01-01" });
    C.limparConfirmacaoLocal("quina");
    assert.equal(C.carregarConfirmacaoLocal("quina", 7199), null);
  } finally {
    if (original === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = original;
  }
});

test("extrairSorteioDeTexto e consultarFontesOnline: não criam concurso #7200 fantasma da Quina", async () => {
  const q = {
    ...quinaInfo(),
    ultimo: { n: 7199, d: "2026-12-30", z: [10, 41, 58, 67, 68] },
    proximo: { n: 7200, d: "2027-01-04" },
  };
  const manchete =
    "O concurso Quina 7199, realizado no dia 30/12/2026, trouxe os números 10, 41, 58, 67 e 68. " +
    "As Loterias Caixa realizarão o próximo sorteio da Quina, de número 7200, no dia 04/01/2027.";
  const r7200 = C.extrairSorteioDeTexto(q, manchete, { concursoEsperado: 7200 });
  assert.ok(r7200.erro);
  const r7199 = C.extrairSorteioDeTexto(q, manchete, { concursoEsperado: 7199 });
  assert.equal(r7199.n, 7199);
  assert.deepEqual(r7199.z, [10, 41, 58, 67, 68]);

  // Próximo futuro impede sondagem de #7200 no RSS
  const urls = [];
  const resFut = await C.consultarFontesOnline(q, {
    forcarNoticias: true,
    agora: "2027-01-01T12:00:00-03:00",
    fetch: async (url) => {
      urls.push(url);
      return { ok: false, status: 503 };
    },
  });
  assert.equal(resFut.novosConcursos.length, 0);
  assert.ok(!urls.some((u) => u.includes("rss2json")));

  // Sem proximo, RSS retornando dezenas idênticas e mesma data do anterior é rejeitado
  const resDup = await C.consultarFontesOnline(
    { ...q, proximo: null },
    {
      forcarNoticias: true,
      agora: "2027-01-01T12:00:00-03:00",
      fetch: async (url) => {
        if (url.includes("api.rss2json.com")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: "ok",
              items: [
                {
                  title: "Quina 7200 (30/12/2026): 10 - 41 - 58 - 67 - 68",
                  description: "Resultado da Quina concurso 7200 (30/12/2026): 10 - 41 - 58 - 67 - 68.",
                  pubDate: "2026-12-30 22:00:00",
                },
              ],
            }),
          };
        }
        return { ok: false, status: 404 };
      },
    },
  );
  assert.equal(resDup.novosConcursos.length, 0);
});
