/* Conferência de atualização pelo calendário oficial, busca em notícias/Google
 * e aplicação reativa de concursos extras no painel estático.
 *
 * Sem DOM obrigatório: testável em Node (CommonJS) e no navegador (UMD).
 */
(function (raiz, fabrica) {
  if (typeof module === "object" && module.exports) module.exports = fabrica(require("./gerador.js"));
  else raiz.Conferencia = fabrica(raiz.Gerador);
})(typeof self !== "undefined" ? self : this, function (Gerador) {
  "use strict";

  const DIAS_SORTEIO = {
    "lotofacil": [0, 1, 2, 3, 4, 5],
    "quina": [0, 1, 2, 3, 4, 5],
    "dia-de-sorte": [0, 1, 2, 3, 4, 5],
    "mega-sena": [0, 2, 4],
    "timemania": [0, 2, 4],
    "dupla-sena": [1, 3, 5],
    "lotomania": [1, 3, 5],
    "super-sete": [1, 3, 5],
  };

  const SLUGS_API = {
    "mega-sena": "megasena",
    "lotofacil": "lotofacil",
    "quina": "quina",
    "lotomania": "lotomania",
    "timemania": "timemania",
    "dupla-sena": "duplasena",
    "dia-de-sorte": "diadesorte",
    "super-sete": "supersete",
  };

  const NOMES_LOTERIA = {
    "mega-sena": "Mega-Sena",
    "lotofacil": "Lotofácil",
    "quina": "Quina",
    "lotomania": "Lotomania",
    "timemania": "Timemania",
    "dupla-sena": "Dupla Sena",
    "dia-de-sorte": "Dia de Sorte",
    "super-sete": "Super Sete",
  };

  const CORTE_MINUTOS = 22 * 60 + 15;
  const MINUTOS_SEMANA = 21 * 60;
  const MINUTOS_DOMINGO = 11 * 60;
  const STORAGE_PREFIX = "loterias_contingencia_v1:";
  const CONFIRM_PREFIX = "loterias_confirmacao_v1:";

  const MESES_PT = {
    jan: 1, janeiro: 1,
    fev: 2, fevereiro: 2,
    mar: 3, "março": 3, marco: 3,
    abr: 4, abril: 4,
    mai: 5, maio: 5,
    jun: 6, junho: 6,
    jul: 7, julho: 7,
    ago: 8, agosto: 8,
    set: 9, setembro: 9,
    out: 10, outubro: 10,
    nov: 11, novembro: 11,
    dez: 12, dezembro: 12,
  };

  /* ---------- datas e horário de Brasília ---------- */

  function parseIsoMs(iso) {
    if (!iso || typeof iso !== "string") return NaN;
    const m = iso.trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return NaN;
    const a = Number(m[1]), mes = Number(m[2]), d = Number(m[3]);
    const dt = new Date(Date.UTC(a, mes - 1, d));
    if (dt.getUTCFullYear() !== a || dt.getUTCMonth() + 1 !== mes || dt.getUTCDate() !== d) return NaN;
    return dt.getTime();
  }

  function parseDataIso(valor) {
    if (!valor || typeof valor !== "string") return null;
    const texto = valor.trim();
    const mIso = texto.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (mIso) {
      const iso = `${mIso[1]}-${mIso[2]}-${mIso[3]}`;
      return Number.isNaN(parseIsoMs(iso)) ? null : iso;
    }
    const mBr = texto.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
    if (mBr) {
      const iso = `${mBr[3]}-${mBr[2]}-${mBr[1]}`;
      return Number.isNaN(parseIsoMs(iso)) ? null : iso;
    }
    return null;
  }

  function fmtBr(iso) {
    if (!iso || iso.length < 10) return "—";
    const [a, m, d] = iso.slice(0, 10).split("-");
    return `${d}/${m}/${a}`;
  }

  function diaSemanaJs(iso) {
    const ms = parseIsoMs(iso);
    return Number.isNaN(ms) ? -1 : new Date(ms).getUTCDay();
  }

  function somarDiasIso(iso, dias) {
    const ms = parseIsoMs(iso);
    return new Date(ms + dias * 86400000).toISOString().slice(0, 10);
  }

  function diffDiasIso(isoA, isoB) {
    return Math.round((parseIsoMs(isoA) - parseIsoMs(isoB)) / 86400000);
  }

  function agoraBrasilia(agora) {
    if (typeof agora === "string") {
      const txt = agora.trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(txt)) return { dataIso: txt, minutos: 12 * 60 };
      const mNaive = txt.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$/);
      if (mNaive) {
        return { dataIso: mNaive[1], minutos: Number(mNaive[2]) * 60 + Number(mNaive[3]) };
      }
      agora = new Date(txt);
    }
    const dt = agora instanceof Date ? agora : new Date();
    const partes = new Intl.DateTimeFormat("en-CA", {
      timeZone: "America/Sao_Paulo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(dt);
    const mapa = {};
    for (const p of partes) mapa[p.type] = p.value;
    return {
      dataIso: `${mapa.year}-${mapa.month}-${mapa.day}`,
      minutos: Number(mapa.hour) * 60 + Number(mapa.minute),
    };
  }

  function proximoDiaSorteio(chave, aposIso) {
    const dias = new Set(DIAS_SORTEIO[chave] || []);
    if (!dias.size) return aposIso;
    let cand = somarDiasIso(aposIso, 1);
    for (let i = 0; i < 14; i++) {
      if (dias.has(diaSemanaJs(cand))) return cand;
      cand = somarDiasIso(cand, 1);
    }
    return cand;
  }

  function faseNoDia(iso, minutos) {
    const inicio = diaSemanaJs(iso) === 0 ? MINUTOS_DOMINGO : MINUTOS_SEMANA;
    if (minutos < inicio) return "antes";
    if (minutos <= CORTE_MINUTOS) return "apuracao";
    return "encerrado";
  }

  /* ---------- avaliação de atualização ---------- */

  function avaliarAtualizacao(info, opcoes = {}) {
    const chave = info && info.chave;
    const diasLista = (info && info.dias_sorteio) || DIAS_SORTEIO[chave] || [];
    const diasRegulares = new Set(diasLista);
    const ultimo = info && info.ultimo;
    const ultimoN = ultimo && ultimo.n ? Number(ultimo.n) : 0;
    const dUltimo = parseDataIso(ultimo && ultimo.d);
    const remoto = opcoes.remoto || null;
    const proximoFonte = (remoto && remoto.proximo) || (opcoes.proximo !== undefined ? opcoes.proximo : info && info.proximo) || null;
    const verificadoOnline = Boolean(opcoes.verificadoOnline);
    const fonteOnline = opcoes.fonteOnline || null;
    const confirmacao = opcoes.confirmacao && typeof opcoes.confirmacao === "object" ? opcoes.confirmacao : null;

    if (!ultimoN || !dUltimo) {
      return {
        status: "sem_dados",
        ehUltimo: false,
        diasDefasado: 0,
        sorteiosPendentes: 0,
        datasEsperadas: [],
        proximo: proximoFonte,
        mensagem: "Sem data do último concurso para conferência.",
        verificadoOnline,
        fonteOnline,
        confirmadoManualmente: false,
        confirmadoEm: null,
        remotoSupera: false,
      };
    }

    const { dataIso: hoje, minutos } = agoraBrasilia(opcoes.agora);

    let dProx = null;
    let nProx = null;
    if (proximoFonte && typeof proximoFonte === "object") {
      const candD = parseDataIso(proximoFonte.d);
      const candN = proximoFonte.n != null ? Number(proximoFonte.n) : null;
      if (candD && candD > dUltimo && (candN == null || candN > ultimoN)) {
        dProx = candD;
        nProx = candN;
      }
    }

    const ultimoRemoto = remoto && remoto.ultimo;
    const remotoSupera = Boolean(ultimoRemoto && ultimoRemoto.n && Number(ultimoRemoto.n) > ultimoN);

    const datasEsperadas = [];
    let emApuracaoHoje = false;

    if (dProx) {
      if (hoje === dProx) {
        const fase = faseNoDia(hoje, minutos);
        if (fase === "encerrado") datasEsperadas.push(dProx);
        else if (fase === "apuracao") emApuracaoHoje = true;
      } else if (hoje > dProx) {
        datasEsperadas.push(dProx);
        let cursor = somarDiasIso(dProx, 1);
        while (cursor <= hoje) {
          if (diasRegulares.has(diaSemanaJs(cursor))) {
            if (cursor < hoje) {
              datasEsperadas.push(cursor);
            } else {
              const fase = faseNoDia(hoje, minutos);
              if (fase === "encerrado") datasEsperadas.push(cursor);
              else if (fase === "apuracao") emApuracaoHoje = true;
            }
          }
          cursor = somarDiasIso(cursor, 1);
        }
      }
    } else {
      let cursor = somarDiasIso(dUltimo, 1);
      while (cursor <= hoje) {
        if (diasRegulares.has(diaSemanaJs(cursor))) {
          if (cursor < hoje) {
            datasEsperadas.push(cursor);
          } else {
            const fase = faseNoDia(hoje, minutos);
            if (fase === "encerrado") datasEsperadas.push(cursor);
            else if (fase === "apuracao") emApuracaoHoje = true;
          }
        }
        cursor = somarDiasIso(cursor, 1);
      }
    }

    if (remotoSupera) {
      const remotoN = Number(ultimoRemoto.n);
      const faltamRemoto = remotoN - ultimoN;
      const sorteiosPendentes = Math.max(datasEsperadas.length, faltamRemoto);
      let diasDefasado = 1;
      if (datasEsperadas.length) diasDefasado = Math.max(1, diffDiasIso(hoje, datasEsperadas[0]));
      else if (dProx && hoje >= dProx) diasDefasado = Math.max(1, diffDiasIso(hoje, dProx));
      else if (hoje > dUltimo) diasDefasado = Math.max(1, diffDiasIso(hoje, dUltimo));

      const dRemoto = parseDataIso(ultimoRemoto.d);
      const dNextIso = dProx || datasEsperadas[0] || dRemoto || proximoDiaSorteio(chave, dUltimo);
      return {
        status: "defasado",
        ehUltimo: false,
        diasDefasado,
        sorteiosPendentes,
        datasEsperadas,
        proximo: { n: ultimoN + 1, d: dNextIso },
        mensagem: `Defasado: o concurso #${remotoN} já foi divulgado (página exibindo #${ultimoN}).`,
        verificadoOnline,
        fonteOnline,
        confirmadoManualmente: false,
        confirmadoEm: null,
        remotoSupera: true,
      };
    }

    const confEm = confirmacao && Number(confirmacao.n) === ultimoN ? parseDataIso(confirmacao.confirmadoEm) : null;
    const confProx = confEm ? parseDataIso(confirmacao.proximoEsperado) : null;
    let datasPendentes = datasEsperadas;
    let emApuracaoAjustado = emApuracaoHoje;
    let confirmacaoAplicada = false;

    if (confEm) {
      datasPendentes = datasEsperadas.filter((dt) => (confProx && confProx > confEm ? dt >= confProx : dt > confEm));
      if (emApuracaoAjustado && (confProx && confProx > confEm ? hoje < confProx : hoje <= confEm)) {
        emApuracaoAjustado = false;
      }
      if (!datasPendentes.length && !emApuracaoAjustado) {
        confirmacaoAplicada = true;
      }
    }

    if (confirmacaoAplicada) {
      let dNextConf;
      if (confProx && confProx >= hoje) dNextConf = confProx;
      else if (dProx && dProx >= hoje) dNextConf = dProx;
      else if (dUltimo >= hoje) dNextConf = proximoDiaSorteio(chave, dUltimo);
      else dNextConf = proximoDiaSorteio(chave, confEm >= hoje ? confEm : hoje);

      const proximoCalc = { n: (dProx && dProx >= hoje && nProx) ? nProx : (ultimoN + 1), d: dNextConf };
      return {
        status: "atualizado",
        ehUltimo: true,
        diasDefasado: 0,
        sorteiosPendentes: 0,
        datasEsperadas: [],
        proximo: proximoCalc,
        mensagem: `Histórico confirmado manualmente (#${ultimoN}, ${fmtBr(dUltimo)}) em ${fmtBr(confEm)}. Próximo sorteio previsto: ${fmtBr(proximoCalc.d)}.`,
        verificadoOnline,
        fonteOnline,
        confirmadoManualmente: true,
        confirmadoEm: confEm,
        remotoSupera: false,
      };
    }

    if (datasPendentes.length) {
      const sorteiosPendentes = datasPendentes.length;
      const diasDefasado = Math.max(1, diffDiasIso(hoje, datasPendentes[0]));
      return {
        status: "defasado",
        ehUltimo: false,
        diasDefasado,
        sorteiosPendentes,
        datasEsperadas: datasPendentes,
        proximo: { n: ultimoN + 1, d: datasPendentes[0] },
        mensagem: `Defasado há ${diasDefasado} dia(s): ${sorteiosPendentes} sorteio(s) esperado(s) desde ${fmtBr(datasPendentes[0])}.`,
        verificadoOnline,
        fonteOnline,
        confirmadoManualmente: false,
        confirmadoEm: null,
        remotoSupera: false,
      };
    }

    if (emApuracaoAjustado) {
      const dNext = dProx && dProx >= hoje ? dProx : hoje;
      return {
        status: "em_apuracao",
        ehUltimo: true,
        diasDefasado: 0,
        sorteiosPendentes: 0,
        datasEsperadas: [],
        proximo: { n: nProx || (ultimoN + 1), d: dNext },
        mensagem: `Sorteio de hoje (${fmtBr(dNext)}) em apuração; #${ultimoN} é o último resultado apurado.`,
        verificadoOnline,
        fonteOnline,
        confirmadoManualmente: false,
        confirmadoEm: null,
        remotoSupera: false,
      };
    }

    let dNext;
    if (dProx && dProx >= hoje) dNext = dProx;
    else if (dUltimo >= hoje) dNext = proximoDiaSorteio(chave, dUltimo);
    else if (diasRegulares.has(diaSemanaJs(hoje))) dNext = hoje;
    else dNext = proximoDiaSorteio(chave, hoje);

    const proximoCalc = { n: (dProx && dProx >= hoje && nProx) ? nProx : (ultimoN + 1), d: dNext };
    return {
      status: "atualizado",
      ehUltimo: true,
      diasDefasado: 0,
      sorteiosPendentes: 0,
      datasEsperadas: [],
      proximo: proximoCalc,
      mensagem: `Último concurso confirmado (#${ultimoN}, ${fmtBr(dUltimo)}). Próximo sorteio previsto: ${fmtBr(proximoCalc.d)}.`,
      verificadoOnline,
      fonteOnline,
      confirmadoManualmente: false,
      confirmadoEm: null,
      remotoSupera: false,
    };
  }

  /* ---------- busca e parser de notícias ---------- */

  function linksBuscaNoticias(info, numeroAlvo) {
    const chave = info.chave;
    const nome = info.nome || NOMES_LOTERIA[chave] || chave;
    const alvo = Number(numeroAlvo) || ((info.ultimo && info.ultimo.n ? Number(info.ultimo.n) : 0) + 1);
    const slugApi = SLUGS_API[chave] || chave;
    const qGoogle = encodeURIComponent(`resultado ${nome} concurso ${alvo} números sorteados`);
    const qGnews = encodeURIComponent(`resultado ${nome} ${alvo}`);
    return [
      { id: "google", rotulo: "Buscar no Google", url: `https://www.google.com/search?q=${qGoogle}` },
      { id: "gnews", rotulo: "Google Notícias", url: `https://news.google.com/search?q=${qGnews}&hl=pt-BR&gl=BR&ceid=BR:pt-419` },
      { id: "g1", rotulo: "G1 Loterias", url: `https://g1.globo.com/loterias/${chave}/` },
      { id: "jovempan", rotulo: "Jovem Pan", url: `https://jovempan.com.br/loterias/${slugApi}/${alvo}/` },
      { id: "acheconcursos", rotulo: "Ache Concursos", url: `https://www.acheconcursos.com.br/loterias/${chave}` },
    ];
  }

  function limparHtml(texto) {
    return String(texto || "")
      .replace(/<(script|style)[^>]*>[\s\S]*?<\/\1>/gi, " ")
      .replace(/<[^>]+>/g, " ")
      .replace(/&nbsp;/gi, " ")
      .replace(/&amp;/gi, "&")
      .replace(/&ndash;|&mdash;/gi, "-")
      .replace(/\s+/g, " ")
      .trim();
  }

  function normalizarDezenas(chave, brutas) {
    if (chave === "lotomania") {
      return brutas.map((v) => (v === 0 ? 100 : v)).sort((a, b) => a - b);
    }
    if (chave === "super-sete") return brutas.slice();
    return brutas.slice().sort((a, b) => a - b);
  }

  function validarDezenas(info, brutas) {
    const k = info.sorteadas;
    if (brutas.length !== k) {
      return { erro: `Encontrados ${brutas.length} números válidos, mas ${info.nome || info.chave} exige ${k} dezenas de ${String(info.min).padStart(2, "0")} a ${info.max}.` };
    }
    const z = normalizarDezenas(info.chave, brutas);
    if (z.some((v) => !Number.isInteger(v) || v < info.min || v > info.max)) {
      return { erro: `Existem dezenas fora da faixa oficial (${String(info.min).padStart(2, "0")} a ${info.max}).` };
    }
    if (!info.posicional && new Set(z).size !== z.length) {
      return { erro: "Há dezenas repetidas no resultado; revise os números antes de aplicar." };
    }
    return { z };
  }

  function extrairDataTexto(texto, anoRef) {
    const mFull = texto.match(/\b(\d{2})\/(\d{2})\/(\d{4})\b/);
    if (mFull) return parseDataIso(`${mFull[3]}-${mFull[2]}-${mFull[1]}`);
    const mExt = texto.match(
      /\b(\d{1,2})\s+(?:de\s+)?(janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\.?(?:\s+de)?\s+(20\d{2})\b/i,
    );
    if (mExt) {
      const mes = MESES_PT[mExt[2].toLowerCase()];
      if (mes) return parseDataIso(`${mExt[3]}-${String(mes).padStart(2, "0")}-${mExt[1].padStart(2, "0")}`);
    }
    const mCurta = texto.match(/\b(\d{2})\/(\d{2})\b/);
    if (mCurta && anoRef) {
      return parseDataIso(`${anoRef}-${mCurta[2]}-${mCurta[1]}`);
    }
    return null;
  }

  function mascararRuidoTexto(texto) {
    return texto
      .replace(/pr[óo]ximo\s+concurso\s*\(\d+\)[^.]*\./gi, " | ")
      .replace(/R\$\s*[\d.,]+(?:\s*(?:milh[õo]es|milh[ãa]o|bilh[õo]es|bilh[ãa]o|mil))?/gi, " | ")
      .replace(/\b\d{1,2}\/\d{1,2}(?:\/\d{2,4})?\b/g, " | ")
      .replace(/\b\d{1,2}h\d{0,2}(?:min)?\b/gi, " | ")
      .replace(/concurso\s*(?:n[º°o.]?\s*)?\d[\d.]*/gi, " | ")
      .replace(/\b\d+\s*(?:acertos?|ganhador(?:es|a)?|apostas?|milh[õo]es|milh[ãa]o|bilh[õo]es|mil|sorteio|dezenas|n[úu]meros)\b/gi, " | ")
      .replace(/\b(?:segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo)(?:-feira)?\s*,?\s*\(?\d{1,2}\)?/gi, " | ");
  }

  function candidatosSequencias(texto, k) {
    const lista = [];
    const rx = /(?:^|[\s:(\[|])((?:\d{1,3})(?:(?:\s*[-–—,;]\s*|\s+e\s+|\s+)\d{1,3})+)(?=$|[\s.,;:)\]|\n])/gi;
    let m;
    while ((m = rx.exec(texto)) !== null) {
      const nums = (m[1].match(/\d{1,3}/g) || []).map(Number);
      if (nums.length >= 2) lista.push(nums);
    }
    // Se nenhuma tem exatamente k, devolve também blocos encontrados para feedback de erro no modo manual
    const exatas = lista.filter((a) => a.length === k);
    return { exatas, todas: lista };
  }

  function extrairSorteioDeTexto(info, texto, opcoes = {}) {
    const limpo = limparHtml(texto);
    if (!limpo) return { erro: "Cole os números ou o trecho da notícia com o resultado." };
    const atual = limpo.replace(/(?:o\s+)?pr[óo]xim[oa]\s+(?:concurso|sorteio)\b[^.!?\n]*[.!?\n]?/gi, " ");
    const nome = info.nome || NOMES_LOTERIA[info.chave] || info.chave;
    const nomeEsc = nome.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");
    const nomeAscii = nome.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");

    let concurso = null;
    const mConc = atual.match(/concurso\s*(?:n[º°o.]?\s*)?(?:d[ao]\s+[^0-9]{2,25}\s+)?(\d{1,2}\.?\d{3}|\d{1,5})\b/i);
    if (mConc) {
      concurso = Number(mConc[1].replace(/\./g, ""));
    } else {
      const rxNome = new RegExp(`(?:${nomeEsc}|${nomeAscii})\\s+(?:hoje\\s*,?\\s*)?(?:concurso\\s+)?(\\d{1,2}\\.?\\d{3}|\\d{3,5})\\b`, "i");
      const mNome = atual.match(rxNome);
      if (mNome) concurso = Number(mNome[1].replace(/\./g, ""));
    }

    if (opcoes.concursoEsperado != null) {
      const esp = Number(opcoes.concursoEsperado);
      const espMil = esp >= 1000 ? `${Math.floor(esp / 1000)}\\.?${String(esp % 1000).padStart(3, "0")}` : String(esp);
      const rxEsp = new RegExp(`\\b(?:${esp}|${espMil})\\b`);
      if (!rxEsp.test(atual)) return { erro: `Concurso #${esp} não encontrado no texto.` };
      if (concurso != null && concurso !== esp) {
        return { erro: `Texto refere-se ao concurso #${concurso}, e não ao #${esp}.` };
      }
      concurso = esp;
    } else if (!concurso) {
      if (opcoes.concursoPadrao) concurso = Number(opcoes.concursoPadrao);
      else return { erro: "Não foi possível identificar o número do concurso." };
    }

    const anoRef = Number((opcoes.dataPadrao && opcoes.dataPadrao.slice(0, 4)) || agoraBrasilia(opcoes.agora).dataIso.slice(0, 4));
    const dataIso = extrairDataTexto(atual, anoRef) || parseDataIso(opcoes.dataPadrao) || null;

    let trecho = atual;
    if (info.chave === "dupla-sena") {
      const mS1 = trecho.match(/(?:1[º°]|primeiro)\s+sorteio\s*[:\-–]\s*(.+?)(?=(?:2[º°]|segundo)\s+sorteio|premia[çc][ãa]o|$)/i);
      if (mS1) trecho = mS1[1];
      else trecho = trecho.split(/(?:2[º°]|segundo)\s+sorteio\s*[:\-–]/i)[0];
    }

    if (info.chave === "super-sete") {
      const mCols = trecho.match(
        /coluna\s*1\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*2\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*3\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*4\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*5\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*6\s*[:\-–]?\s*(\d)\b.{0,20}?coluna\s*7\s*[:\-–]?\s*(\d)\b/i,
      );
      if (mCols) {
        const val = validarDezenas(info, [1, 2, 3, 4, 5, 6, 7].map((i) => Number(mCols[i])));
        if (val.z) return { n: concurso, d: dataIso, z: val.z, origem: opcoes.origem || "noticia" };
      }
    }

    const mascarado = mascararRuidoTexto(trecho);
    const gatilhos = [
      /(?:n[úu]meros?|dezenas?)\s+sortead[oa]s?(?:\s+foram)?\s*[:\-–]?\s*(.+)/i,
      /sortead[oa]s?\s*(?:foram)?\s*[:\-–]\s*(.+)/i,
      /resultado(?:\s+d[ao]\s+[^:]+)?\s*[:\-–]\s*(.+)/i,
      /:\s*(.+)/,
    ];

    let ultimoErro = null;
    const tentarBloco = (bloco) => {
      const { exatas, todas } = candidatosSequencias(bloco, info.sorteadas);
      for (const seq of exatas) {
        const val = validarDezenas(info, seq);
        if (val.z) return val.z;
        ultimoErro = val.erro;
      }
      if (!ultimoErro && todas.length) {
        const maisProxima = todas.slice().sort((a, b) => Math.abs(a.length - info.sorteadas) - Math.abs(b.length - info.sorteadas))[0];
        ultimoErro = validarDezenas(info, maisProxima).erro;
      }
      return null;
    };

    for (const rx of gatilhos) {
      const m = mascarado.match(rx);
      if (m) {
        const z = tentarBloco(m[1]);
        if (z) return { n: concurso, d: dataIso, z, origem: opcoes.origem || "noticia" };
      }
    }
    const zGeral = tentarBloco(mascarado);
    if (zGeral) return { n: concurso, d: dataIso, z: zGeral, origem: opcoes.origem || "noticia" };

    return {
      erro: ultimoErro || `Não encontrei ${info.sorteadas} dezenas válidas (de ${String(info.min).padStart(2, "0")} a ${info.max}) no texto informado.`,
    };
  }

  /* ---------- consulta online no navegador ---------- */

  async function fetchJsonTimeout(fetchImpl, url, ms = 8000) {
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), ms) : null;
    try {
      const resp = await fetchImpl(url, ctrl ? { signal: ctrl.signal } : undefined);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return await resp.json();
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function normalizarRegistroApi(info, payload) {
    if (!payload || typeof payload !== "object") return null;
    const n = Number(payload.concurso || payload.numero);
    const brutas = Array.isArray(payload.dezenas) ? payload.dezenas : payload.listaDezenas;
    if (!n || !Array.isArray(brutas) || !brutas.length) return null;
    let nums = brutas.map(Number);
    if (info.chave === "dupla-sena" && nums.length >= 12) nums = nums.slice(0, 6);
    const val = validarDezenas(info, nums);
    if (!val.z) return null;
    const d = parseDataIso(payload.data || payload.dataApuracao);
    let proximo = null;
    if (payload.proximoConcurso && payload.dataProximoConcurso) {
      const dp = parseDataIso(payload.dataProximoConcurso);
      if (dp) proximo = { n: Number(payload.proximoConcurso), d: dp };
    }
    return { registro: { n, d, z: val.z, origem: "api-espelho" }, proximo };
  }

  async function consultarRssNoticias(fetchImpl, info, numeroAlvo, agora) {
    const nome = info.nome || NOMES_LOTERIA[info.chave] || info.chave;
    const feeds = [
      {
        origem: "bing-noticias",
        rss: `https://www.bing.com/news/search?q=${encodeURIComponent(`${nome} ${numeroAlvo} resultado numeros sorteados`)}&format=rss&mkt=pt-BR`,
      },
      {
        origem: "google-noticias",
        rss: `https://news.google.com/rss/search?q=${encodeURIComponent(`"${nome}" "${numeroAlvo}" resultado`)}&hl=pt-BR&gl=BR&ceid=BR:pt-419`,
      },
    ];
    const grupos = new Map();
    const fontesUsadas = new Set();

    await Promise.all(feeds.map(async ({ origem, rss }) => {
      try {
        const apiUrl = `https://api.rss2json.com/v1/api.json?rss_url=${encodeURIComponent(rss)}`;
        const json = await fetchJsonTimeout(fetchImpl, apiUrl, 8000);
        if (!json || json.status !== "ok" || !Array.isArray(json.items)) return;
        for (const item of json.items) {
          const texto = `${item.title || ""}. ${item.description || ""} ${item.content || ""}`;
          const dataPub = item.pubDate ? String(item.pubDate).slice(0, 10) : undefined;
          const res = extrairSorteioDeTexto(info, texto, {
            concursoEsperado: numeroAlvo,
            dataPadrao: dataPub,
            agora,
            origem,
          });
          if (res && !res.erro && res.z) {
            const chaveZ = res.z.join(",");
            if (!grupos.has(chaveZ)) grupos.set(chaveZ, []);
            grupos.get(chaveZ).push(res);
            fontesUsadas.add(origem);
          }
        }
      } catch (_) {
        // segue para as demais fontes
      }
    }));

    if (!grupos.size) return { registro: null, fontes: [] };
    const ordenado = [...grupos.entries()].sort((a, b) => b[1].length - a[1].length);
    if (ordenado.length > 1 && ordenado[0][1].length <= ordenado[1][1].length) {
      return { registro: null, fontes: [...fontesUsadas] };
    }
    const vencedor = ordenado[0][1].find((r) => r.d) || ordenado[0][1][0];
    return {
      registro: { ...vencedor, origem: [...new Set(ordenado[0][1].map((r) => r.origem))].join("+") },
      fontes: [...fontesUsadas],
    };
  }

  async function consultarFontesOnline(info, opcoes = {}) {
    const fetchImpl = opcoes.fetch || (typeof fetch === "function" ? fetch.bind(globalThis) : null);
    const confirmacao = opcoes.confirmacao || null;
    if (!fetchImpl) {
      const diag = avaliarAtualizacao(info, { agora: opcoes.agora, confirmacao });
      return { ok: false, ultimoRemoto: null, proximoRemoto: null, novosConcursos: [], fontes: [], diag };
    }

    const slug = SLUGS_API[info.chave];
    const ultimoLocalN = info.ultimo && info.ultimo.n ? Number(info.ultimo.n) : 0;
    const hojeIso = agoraBrasilia(opcoes.agora).dataIso;
    const novosMap = new Map();
    const fontes = new Set();
    let ultimoRemoto = null;
    let proximoRemoto = null;
    let apiOk = false;

    try {
      const latest = await fetchJsonTimeout(fetchImpl, `https://loteriascaixa-api.herokuapp.com/api/${slug}/latest`, 8000);
      const norm = normalizarRegistroApi(info, latest);
      if (norm) {
        apiOk = true;
        fontes.add("api-espelho");
        ultimoRemoto = norm.registro;
        proximoRemoto = norm.proximo;
        if (norm.registro.n > ultimoLocalN) {
          novosMap.set(norm.registro.n, norm.registro);
          const faltaInicio = ultimoLocalN + 1;
          const faltaFim = Math.min(norm.registro.n - 1, ultimoLocalN + 5);
          const intermediarios = [];
          for (let n = faltaInicio; n <= faltaFim; n++) intermediarios.push(n);
          await Promise.all(intermediarios.map(async (n) => {
            try {
              const p = await fetchJsonTimeout(fetchImpl, `https://loteriascaixa-api.herokuapp.com/api/${slug}/${n}`, 8000);
              const nr = normalizarRegistroApi(info, p);
              if (nr && nr.registro.n === n) novosMap.set(n, nr.registro);
            } catch (_) {}
          }));
        }
      }
    } catch (_) {
      // fallback para RSS de notícias abaixo
    }

    const diagParcial = avaliarAtualizacao(info, {
      agora: opcoes.agora,
      proximo: proximoRemoto || info.proximo,
      remoto: ultimoRemoto ? { ultimo: ultimoRemoto, proximo: proximoRemoto } : null,
      verificadoOnline: apiOk,
      fonteOnline: fontes.size ? [...fontes].join(", ") : null,
      confirmacao,
    });

    if (opcoes.forcarNoticias || !apiOk || diagParcial.status === "defasado") {
      const maxBusca = Math.max(1, Math.min(3, diagParcial.sorteiosPendentes || 1));
      const baseN = novosMap.size ? Math.max(...novosMap.keys()) : ultimoLocalN;
      const proximoEfetivo = proximoRemoto || info.proximo;
      let prevZ = info.ultimo && Array.isArray(info.ultimo.z) ? info.ultimo.z.slice() : null;
      let prevD = parseDataIso(info.ultimo && info.ultimo.d);
      if (novosMap.size) {
        const ultimoAceito = novosMap.get(baseN);
        if (ultimoAceito) {
          prevZ = Array.isArray(ultimoAceito.z) ? ultimoAceito.z.slice() : prevZ;
          prevD = parseDataIso(ultimoAceito.d) || prevD;
        }
      }
      for (let i = 1; i <= maxBusca; i++) {
        const alvoN = baseN + i;
        if (novosMap.has(alvoN)) continue;
        if (
          proximoEfetivo &&
          proximoEfetivo.d &&
          parseDataIso(proximoEfetivo.d) > hojeIso &&
          alvoN >= Number(proximoEfetivo.n)
        ) {
          break;
        }
        const rssRes = await consultarRssNoticias(fetchImpl, info, alvoN, opcoes.agora);
        for (const f of rssRes.fontes) fontes.add(f);
        if (rssRes.registro) {
          const candD = parseDataIso(rssRes.registro.d);
          const mesmasDez =
            prevZ &&
            Array.isArray(rssRes.registro.z) &&
            rssRes.registro.z.length === prevZ.length &&
            rssRes.registro.z.every((v, idx) => v === prevZ[idx]);
          if (mesmasDez && (!candD || !prevD || candD <= prevD)) break;
          if (candD && prevD && candD < prevD) break;
          novosMap.set(alvoN, rssRes.registro);
          prevZ = rssRes.registro.z.slice();
          prevD = candD || prevD;
          if (!ultimoRemoto || alvoN > ultimoRemoto.n) ultimoRemoto = rssRes.registro;
        } else {
          break;
        }
      }

      if (opcoes.forcarNoticias && !novosMap.size) {
        try {
          const bruto = await fetchJsonTimeout(
            fetchImpl,
            `https://raw.githubusercontent.com/jacksonmonteiro83/loterias-dashboard/main/data/raw/${slug}.json`,
            10000,
          );
          if (bruto && typeof bruto === "object") {
            fontes.add("loterias-dashboard");
            for (const item of Object.values(bruto)) {
              if (!item || typeof item !== "object") continue;
              const nItem = Number(item.numero);
              if (nItem > ultimoLocalN && Array.isArray(item.dezenas)) {
                let nums = item.dezenas.map(Number);
                if (info.chave === "dupla-sena" && nums.length >= 12) nums = nums.slice(0, 6);
                const val = validarDezenas(info, nums);
                if (val.z) {
                  const reg = { n: nItem, d: parseDataIso(item.data), z: val.z, origem: "loterias-dashboard" };
                  novosMap.set(nItem, reg);
                  if (!ultimoRemoto || nItem > ultimoRemoto.n) ultimoRemoto = reg;
                }
              }
            }
          }
        } catch (_) {}
      }
    }

    const novosConcursos = [...novosMap.keys()].sort((a, b) => a - b).map((n) => novosMap.get(n));
    const fonteTexto = fontes.size ? [...fontes].join(", ") : null;
    const diag = avaliarAtualizacao(info, {
      agora: opcoes.agora,
      proximo: proximoRemoto || info.proximo,
      remoto: ultimoRemoto ? { ultimo: ultimoRemoto, proximo: proximoRemoto } : null,
      verificadoOnline: fontes.size > 0,
      fonteOnline: fonteTexto,
      confirmacao,
    });

    return {
      ok: fontes.size > 0,
      ultimoRemoto,
      proximoRemoto,
      novosConcursos,
      fontes: [...fontes],
      diag,
    };
  }

  /* ---------- atualização reativa dos dados do painel ---------- */

  function clonar(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function mediaEDp(valores) {
    const n = valores.length;
    if (!n) return [0, 0];
    const media = valores.reduce((s, v) => s + v, 0) / n;
    const variancia = valores.reduce((s, v) => s + (v - media) ** 2, 0) / Math.max(1, n - 1);
    return [Number(media.toFixed(2)), Number(Math.sqrt(variancia).toFixed(2))];
  }

  function aplicarConcursosExtras(dadosBase, extras) {
    if (!dadosBase || dadosBase.vazio || !Array.isArray(extras) || !extras.length) return dadosBase;
    const baseN = dadosBase.ultimo && dadosBase.ultimo.n ? Number(dadosBase.ultimo.n) : 0;
    const validosMap = new Map();
    for (const item of extras) {
      if (!item || Number(item.n) <= baseN || !Array.isArray(item.z)) continue;
      const val = validarDezenas(dadosBase, item.z.map(Number));
      if (!val.z) continue;
      validosMap.set(Number(item.n), {
        n: Number(item.n),
        d: parseDataIso(item.d) || item.d || null,
        z: val.z,
        origem: item.origem || "contingência",
      });
    }
    if (!validosMap.size) return dadosBase;

    const extrasOrdenados = [...validosMap.keys()].sort((a, b) => a - b).map((n) => validosMap.get(n));
    const novo = clonar(dadosBase);
    let anterior = (novo.ultimo && novo.ultimo.z) ? novo.ultimo.z.slice() : null;
    const recentes = Array.isArray(novo.recentes) ? novo.recentes.slice() : [];
    const atraso = (!novo.posicional && Array.isArray(novo.atraso)) ? novo.atraso.slice() : null;

    for (const ex of extrasOrdenados) {
      let repetidas = null;
      if (anterior) {
        if (novo.posicional) {
          repetidas = ex.z.reduce((s, v, idx) => s + (v === anterior[idx] ? 1 : 0), 0);
        } else {
          const setAnt = new Set(anterior);
          repetidas = ex.z.filter((v) => setAnt.has(v)).length;
        }
      }
      const padrao = (!novo.posicional && Gerador) ? Gerador.padraoLinhas(novo.perfil, ex.z) : "";
      const rScore = (novo.perfil && Gerador) ? Gerador.pontuarJogo(novo.perfil, ex.z, anterior) : { score: 0, aprovado: false };
      recentes.push({
        n: ex.n,
        d: ex.d,
        z: ex.z.slice(),
        s: rScore.score,
        a: rScore.aprovado ? 1 : 0,
        p: padrao,
        r: repetidas,
        za: anterior ? anterior.slice() : null,
      });

      if (atraso) {
        const setZ = new Set(ex.z);
        for (let i = 0; i < atraso.length; i++) {
          atraso[i] = setZ.has(novo.min + i) ? 0 : atraso[i] + 1;
        }
      }
      anterior = ex.z;
    }

    const ultimoExtra = extrasOrdenados[extrasOrdenados.length - 1];
    novo.n = dadosBase.n + extrasOrdenados.length;
    novo.ultimo = {
      n: ultimoExtra.n,
      d: ultimoExtra.d || dadosBase.ultimo.d,
      z: ultimoExtra.z.slice(),
    };
    if (dadosBase.completo && extrasOrdenados[0].n === baseN + 1 &&
        extrasOrdenados.every((e, i) => i === 0 || e.n === extrasOrdenados[i - 1].n + 1)) {
      novo.completo = true;
      novo.faltantes = 0;
    }

    novo.recentes = recentes.slice(-15);

    if (atraso && novo.atraso_ref) {
      novo.atraso = atraso;
      const p = novo.sorteadas / (novo.max - novo.min + 1);
      novo.atraso_ref.cauda = atraso.map((a) => Number(((1 - p) ** a).toFixed(6)));
      novo.atraso_ref.acima_p95 = atraso.filter((a) => a >= novo.atraso_ref.p95).length;
    }

    // Recalcula painéis da janela de exibição (últimos 15 concursos)
    if (novo.ultimos && novo.recentes.length) {
      const jan = novo.recentes;
      const nW = jan.length;
      novo.ultimos.n = nW;
      novo.ultimos.primeiro = { n: jan[0].n };

      if (novo.posicional) {
        const cols = Array.from({ length: novo.sorteadas }, () => new Array(novo.max - novo.min + 1).fill(0));
        for (const c of jan) {
          c.z.forEach((dig, idx) => { cols[idx][dig - novo.min]++; });
        }
        novo.ultimos.colunas = cols;
        if (novo.ultimos.freq_ref && novo.ultimos.freq_ref.banda) {
          const [lo, hi] = novo.ultimos.freq_ref.banda;
          novo.ultimos.freq_ref.fora_banda = cols.reduce(
            (acc, linha) => acc + linha.filter((v) => v < lo || v > hi).length, 0,
          );
        }
      } else {
        const freq = new Array(novo.max - novo.min + 1).fill(0);
        for (const c of jan) for (const d of c.z) freq[d - novo.min]++;
        novo.ultimos.freq = freq;
        if (novo.ultimos.freq_ref && novo.ultimos.freq_ref.banda) {
          const [lo, hi] = novo.ultimos.freq_ref.banda;
          novo.ultimos.freq_ref.fora_banda = freq.filter((v) => v < lo || v > hi).length;
        }
      }

      if (novo.ultimos.soma && Array.isArray(novo.ultimos.soma.bins)) {
        const somas = jan.map((c) => c.z.reduce((s, v) => s + v, 0));
        for (const bin of novo.ultimos.soma.bins) bin.obs = 0;
        const bins = novo.ultimos.soma.bins;
        for (const s of somas) {
          let alvo = bins[bins.length - 1];
          for (const b of bins) {
            if (s <= b.fim) { alvo = b; break; }
          }
          if (alvo) alvo.obs++;
        }
        const [mObs, dpObs] = mediaEDp(somas);
        novo.ultimos.soma.media_obs = mObs;
        novo.ultimos.soma.dp_obs = dpObs;
      }

      if (novo.ultimos.repeticao && Array.isArray(novo.ultimos.repeticao.obs)) {
        const repObs = new Array(novo.ultimos.repeticao.obs.length).fill(0);
        const reps = [];
        for (const c of jan) {
          if (c.r != null && c.r < repObs.length) {
            repObs[c.r]++;
            reps.push(c.r);
          }
        }
        novo.ultimos.repeticao.obs = repObs;
        novo.ultimos.repeticao.pares = reps.length;
        novo.ultimos.repeticao.media_obs = reps.length
          ? Number((reps.reduce((s, v) => s + v, 0) / reps.length).toFixed(3))
          : null;
      }

      if (!novo.posicional && Array.isArray(novo.ultimos.padroes)) {
        const contPad = new Map();
        for (const c of jan) {
          if (c.p) contPad.set(c.p, (contPad.get(c.p) || 0) + 1);
        }
        for (const pObj of novo.ultimos.padroes) {
          const obs = contPad.get(pObj.padrao) || 0;
          const q = (pObj.esperado_pct || 0) / 100;
          const dp = Math.sqrt(nW * q * (1 - q));
          pObj.quantidade = obs;
          pObj.percentual = Number(((100 * obs) / nW).toFixed(2));
          pObj.z = dp > 0 ? Number(((obs - nW * q) / dp).toFixed(2)) : 0;
        }
        const top3 = new Set(novo.padroes_top3 || []);
        const cobObs = jan.filter((c) => top3.has(c.p)).length;
        novo.ultimos.padroes_top3_observado_pct = Number(((100 * cobObs) / nW).toFixed(2));
      }
    }

    if (novo.proximo && novo.ultimo.n >= novo.proximo.n) {
      novo.proximo = null;
    }

    novo.contingencia = {
      quantidade: extrasOrdenados.length,
      numeros: extrasOrdenados.map((e) => e.n),
      fontes: [...new Set(extrasOrdenados.map((e) => e.origem))],
    };
    return novo;
  }

  /* ---------- persistência local (localStorage) ---------- */

  function storageSeguro() {
    try {
      return typeof globalThis !== "undefined" && globalThis.localStorage ? globalThis.localStorage : null;
    } catch (_) {
      return null;
    }
  }

  function carregarExtrasLocais(chave, ultimoBaseN) {
    const ls = storageSeguro();
    if (!ls) return [];
    try {
      const bruto = ls.getItem(`${STORAGE_PREFIX}${chave}`);
      if (!bruto) return [];
      const lista = JSON.parse(bruto);
      if (!Array.isArray(lista)) return [];
      const filtrados = lista.filter((item) => item && Number(item.n) > Number(ultimoBaseN || 0));
      if (filtrados.length !== lista.length) {
        if (filtrados.length) ls.setItem(`${STORAGE_PREFIX}${chave}`, JSON.stringify(filtrados));
        else ls.removeItem(`${STORAGE_PREFIX}${chave}`);
      }
      return filtrados;
    } catch (_) {
      return [];
    }
  }

  function salvarExtrasLocais(chave, extras) {
    const ls = storageSeguro();
    if (!ls) return;
    try {
      const unicos = new Map();
      for (const item of extras || []) {
        if (item && item.n) unicos.set(Number(item.n), item);
      }
      const ordenados = [...unicos.keys()].sort((a, b) => a - b).map((n) => unicos.get(n));
      if (ordenados.length) ls.setItem(`${STORAGE_PREFIX}${chave}`, JSON.stringify(ordenados));
      else ls.removeItem(`${STORAGE_PREFIX}${chave}`);
    } catch (_) {}
  }

  function limparExtrasLocais(chave) {
    const ls = storageSeguro();
    if (!ls) return;
    try {
      ls.removeItem(`${STORAGE_PREFIX}${chave}`);
    } catch (_) {}
  }

  function carregarConfirmacaoLocal(chave, ultimoAtualN) {
    const ls = storageSeguro();
    if (!ls) return null;
    try {
      const bruto = ls.getItem(`${CONFIRM_PREFIX}${chave}`);
      if (!bruto) return null;
      const obj = JSON.parse(bruto);
      const n = obj && obj.n != null ? Number(obj.n) : NaN;
      const confirmadoEm = obj ? parseDataIso(obj.confirmadoEm) : null;
      if (!Number.isInteger(n) || !confirmadoEm || n !== Number(ultimoAtualN)) {
        ls.removeItem(`${CONFIRM_PREFIX}${chave}`);
        return null;
      }
      return {
        n,
        d: parseDataIso(obj.d) || obj.d || null,
        confirmadoEm,
        proximoEsperado: parseDataIso(obj.proximoEsperado) || null,
      };
    } catch (_) {
      try { ls.removeItem(`${CONFIRM_PREFIX}${chave}`); } catch (__) {}
      return null;
    }
  }

  function salvarConfirmacaoLocal(chave, registro) {
    const ls = storageSeguro();
    if (!ls || !registro || !registro.n) return;
    try {
      const payload = {
        n: Number(registro.n),
        d: parseDataIso(registro.d) || registro.d || null,
        confirmadoEm: parseDataIso(registro.confirmadoEm) || agoraBrasilia().dataIso,
        proximoEsperado: parseDataIso(registro.proximoEsperado) || null,
      };
      ls.setItem(`${CONFIRM_PREFIX}${chave}`, JSON.stringify(payload));
    } catch (_) {}
  }

  function limparConfirmacaoLocal(chave) {
    const ls = storageSeguro();
    if (!ls) return;
    try {
      ls.removeItem(`${CONFIRM_PREFIX}${chave}`);
    } catch (_) {}
  }

  return {
    DIAS_SORTEIO,
    SLUGS_API,
    NOMES_LOTERIA,
    parseDataIso,
    fmtBr,
    agoraBrasilia,
    proximoDiaSorteio,
    avaliarAtualizacao,
    linksBuscaNoticias,
    extrairSorteioDeTexto,
    consultarFontesOnline,
    aplicarConcursosExtras,
    carregarExtrasLocais,
    salvarExtrasLocais,
    limparExtrasLocais,
    carregarConfirmacaoLocal,
    salvarConfirmacaoLocal,
    limparConfirmacaoLocal,
  };
});
