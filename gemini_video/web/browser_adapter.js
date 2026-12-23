/* Explicitly loaded only by --browser-demo. Only synthetic result files are accepted; validation uses the isolated loopback demo. */
'use strict';
(() => {
  const request = async (route, body = {}) => {
    const response = await fetch('/api/' + route, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), credentials: 'omit'});
    if (!response.ok) throw new Error('Demo request failed');
    return response.json();
  };
  let input, clipInput, scenario, catalogScenario, clipResolve, clipSelection, clipFilename, pendingKind;
  let clipIdentity = null, clipDocument = null, clipExportStatus = '';
  const documents = new Map(), documentAttempts = {};
  const register = (kind, current, previous = []) => { const id = crypto.randomUUID(); documents.set(id, {kind, current, attempts:previous}); return id; };
  let selectedKind = null, clipSelected = false, clipVerified = false, clipResult = null, clipBusy = false, reportResults = {}, attempts = {};
  const select = file => request('select', {name: file ? file.name : '', type: file ? file.type : ''});
  const equalSource = (a,b) => !!a && !!b && a.size === b.size && a.sha256 === b.sha256;
  const expectedSource = () => {
    const current = documents.get(clipDocument)?.current;
    return current?.result?.provenance?.source_identity || current?.source_identity;
  };
  async function selectClip(file) {
    if (!file) return {cancelled:true};
    if (!/\.(mp4|mov|m4v)$/i.test(file.name)) return {error:'Selecciona un vídeo MP4 o MOV.'};
    if (!file.size || file.size > 16 * 1024 * 1024) return {error:'La demo admite archivos sintéticos de hasta 16 MiB.'};
    const bytes = await file.arrayBuffer();
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    clipIdentity = {algorithm:'sha256', size:file.size, basis:'captured',
      sha256:[...hash].map(n => n.toString(16).padStart(2,'0')).join('')};
    selectedKind = 'clip'; clipSelected = true; clipVerified = equalSource(clipIdentity, expectedSource());
    clipSelection = crypto.randomUUID(); clipFilename = file.name;
    return clipMediaState();
  }
  function clipMediaState() {
    return {filename:selectedKind === 'clip' && clipSelected ? clipFilename : null,
      duration:selectedKind === 'clip' && clipSelected ? 12 : null,
      selection:selectedKind === 'clip' && clipSelected ? clipSelection : null,
      preview_url:selectedKind === 'clip' && clipSelected ? '/synthetic-clip' : null,
      verified:selectedKind === 'clip' && clipVerified,
      association:clipVerified ? 'verified' : expectedSource() && clipIdentity && !equalSource(expectedSource(),clipIdentity) ? 'mismatch' : 'unknown',
      association_basis:expectedSource()?.basis || null, busy:false, synthetic:true,
      status:'Vista previa sintética del navegador.'};
  }
  function chooseClip() {
    if (clipBusy) return Promise.resolve({error:'Análisis en curso.'});
    return new Promise(resolve => { clipResolve = resolve; clipInput.click(); });
  }
  const download = (name, content, type) => {
    const url = URL.createObjectURL(new Blob([content], {type}));
    const link = document.createElement('a');
    link.href = url; link.download = name; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  window.pywebview = {api: {
    state: () => request('state'),
    clip_view: active => { if (!active && selectedKind === 'clip') { selectedKind = null; clipSelected = clipVerified = false; clipSelection = clipFilename = clipIdentity = null; } return Promise.resolve(true); },
    clear_clip_media: () => { if (selectedKind !== 'clip' || clipBusy) return Promise.resolve(false); selectedKind = null; clipSelected = clipVerified = false; clipSelection = clipFilename = clipIdentity = null; return Promise.resolve(true); },
    media_state: kind => kind === 'clip' ? Promise.resolve(clipMediaState()) : Promise.resolve({filename: kind === selectedKind && clipSelected ? 'video-sintetico.mp4' : null, duration: clipSelected && kind === selectedKind ? (kind === 'partidos' ? 2700 : 180) : null, verified: kind === selectedKind && clipVerified, busy: false, status: 'Vídeo sintético simulado; reproducción y recorte disponibles en escritorio.'}),
    choose_media: kind => { if (kind === 'clip') return chooseClip(); if (clipBusy) return Promise.resolve({error:'Análisis en curso.'}); if (!['clip', 'partidos', 'jugador'].includes(kind)) return Promise.resolve({error:'Disponible solo en escritorio.'}); selectedKind = kind; clipSelected = true; clipVerified = false; return window.pywebview.api.media_state(kind); },
    activate_clip_document: id => {
      if (documents.get(id)?.kind !== 'clip') return Promise.resolve(false);
      clipDocument = id; clipVerified = equalSource(clipIdentity, expectedSource()); return Promise.resolve(true);
    },
    verify_clip_source: selection => Promise.resolve(selectedKind === 'clip' && clipSelected && selection === clipSelection && clipVerified && equalSource(clipIdentity, expectedSource())),
    verify_media: (kind, value, selection) => {
      if (kind === 'clip' && selection != null && selection !== clipSelection) return Promise.resolve(false);
      if (kind === 'clip' && value && expectedSource() && !equalSource(clipIdentity, expectedSource())) return Promise.resolve(false);
      if (kind === 'clip' && value && clipDocument && !expectedSource() && clipIdentity)
        documents.get(clipDocument).current.source_identity = {...clipIdentity, basis:'user_confirmed'};
      clipVerified = kind === selectedKind && clipSelected && value; return Promise.resolve(kind === selectedKind && clipSelected);
    },
    clip_export_state: () => Promise.resolve({busy:false, progress:1, status:clipExportStatus}),
    cancel_clip_export: () => Promise.resolve(false),
    export_clip: async (id, choices, chart, pdfCharts) => {
      try {
        const entry = documents.get(id);
        if (!entry || id !== clipDocument || choices.includes('original'))
          return {error:'La exportación de vídeo está disponible en escritorio.'};
        const document = {format:'gemini-video-document',version:1,current:entry.current,attempts:entry.attempts};
        const result = await request('clip-export', {document, choices, chart, pdfCharts});
        const bytes = Uint8Array.from(atob(result.data), c => c.charCodeAt(0));
        download(result.name, bytes, 'application/octet-stream'); clipExportStatus = 'Exportación sintética guardada.';
        return {started:true};
      } catch (_) { return {error:'No se pudo exportar la demostración.'}; }
    },
    analyze_clip: (context, instruction, options, tracking=false) => window.pywebview.api.analyze_report('clip', context, instruction, options, null, null, tracking),
    analyze_report: async (kind, context, instruction, options, half, identity, tracking=false) => {
      if (!clipSelected || selectedKind !== kind || clipBusy || (kind === 'partidos' && !['first', 'second'].includes(half)) || (kind === 'jugador' && !identity?.name.trim())) return false;
      clipBusy = true; pendingKind = kind; const selection = clipSelection; clipResult = null; delete reportResults[kind];
      const chosen = scenario.value;
      setTimeout(async () => {
        if (chosen === 'unavailable') clipResult = {...await request('generation-error-fixture'), project:'Proyecto sintético', model:options.model, filename:kind === 'clip' ? clipFilename : 'video-sintetico.mp4'};
        else if (chosen === 'error') clipResult = {error:'Error sintético de generación.', project:'Proyecto sintético', model:options.model, filename:'video-sintetico.mp4'};
        else if (chosen === 'partial') clipResult = {dto: {report: {version:1, sections:[{id:'synthetic-partial', kind, partial:true, source_text:'Respuesta sintética truncada: {', limitations:['Respuesta incompleta.']}]}, by_id:{}}, finish_reason:'MAX_TOKENS', model:options.model, project:'Proyecto sintético', filename:'video-sintetico.mp4'};
        else {
          const dto = kind === 'clip' ? await request('clip-fixture', tracking ? {tracking:true} : {}) : await request('report-fixture', {kind});
          if (kind === 'partidos' && half === 'second') {
            dto.report.sections[0].context = 'Ejemplo sintético · Segunda mitad seleccionada; equipos y acciones inventados.';
            dto.report.sections[0].events.forEach(event => delete event.game_clock);
          }
          clipResult = {dto, finish_reason:'STOP', model:options.model, project:'Proyecto sintético', filename:kind === 'clip' ? clipFilename : 'video-sintetico.mp4', selection:kind === 'clip' ? selection : null};
          if (kind === 'clip' && selection === clipSelection) clipVerified = true;
        }
        if (clipResult.dto) {
          try {
            const archive = await request('mock-archive', {report:clipResult.dto.report, options, half:kind === 'partidos' ? half : null, identity:kind === 'jugador' ? identity : null, focus:instruction, partial:chosen === 'partial'});
            (attempts[kind] ||= []).push(archive); clipResult.attempt_index = attempts[kind].length - 1;
          } catch (_) { /* A mock result without a valid archive remains visible. */ }
        }
        if (clipResult.error) {
          try { const mock = await request('mock-archive', {report:{version:1, sections:[{id:'mock-error',kind,source_text:'',partial:true}]}, options, half:kind === 'partidos' ? half : null, identity:kind === 'jugador' ? identity : null, focus:instruction, partial:true}); clipResult.mockOptions = mock.provenance.metadata.options; } catch (_) {}
        }
        const list = (documentAttempts[kind] ||= []);
        if (clipResult.dto && Number.isInteger(clipResult.attempt_index)) {
          const archive = attempts[kind][clipResult.attempt_index];
          if (kind === 'clip' && clipIdentity) archive.provenance.source_identity = {...clipIdentity};
          list.push({result:archive, error:null, request:null, focus:instruction});
          clipResult.document_id = register(kind, {origin:'generated', report:archive.report, result:archive});
          if (kind === 'clip') { clipDocument = clipResult.document_id; clipVerified = equalSource(clipIdentity, expectedSource()); }
        } else {
          list.push({result:null, error:clipResult.error || 'Error sintético', request:{project:'Proyecto sintético', model:options.model, source_basename:'video-sintetico.mp4', created_at:new Date().toISOString(), half:kind === 'partidos' ? half : null, identity:kind === 'jugador' ? identity : null, options:clipResult.mockOptions || {model:options.model}}, focus:instruction});
        }
        clipResult.document_attempt_index = list.length - 1;
        reportResults[kind] = clipResult; clipBusy = false;
      }, 400);
      return true;
    },
    clip_result: () => Promise.resolve({busy:clipBusy, result:clipResult}),
    report_result: kind => Promise.resolve({busy:clipBusy && pendingKind === kind, result:reportResults[kind]}),
    play_media: () => Promise.resolve(false),
    stop_media: () => Promise.resolve(false),
    compile_media: () => Promise.resolve({error: 'Demostración sintética: compilación disponible solo en escritorio.'}),
    trim_media: () => Promise.resolve({error: 'Disponible solo en la aplicación de escritorio.'}),
    cancel_trim: () => Promise.resolve(false),
    save_player_card: async (report, identity) => { const result = await request('player-card', {report, identity}); if (result.svg) { download('jugador.svg', result.svg, 'image/svg+xml'); return {saved:true}; } return {error:'No se pudo generar la tarjeta.'}; },
    report_fixture: async kind => { const dto = await request('report-fixture', {kind}); dto.document_id = register(kind, {origin:'example',report:dto.report,result:null}); return dto; },
    save_document: async (kind, id, indexes, lineageId) => { try { const entry = documents.get(id); if (!entry || entry.kind !== kind || !Array.isArray(indexes) || indexes.some(i => !Number.isInteger(i) || !documentAttempts[kind]?.[i])) throw Error(); const lineage = lineageId && lineageId !== id ? documents.get(lineageId) : entry; if (!lineage || lineage.kind !== kind) throw Error(); const doc = {format:'gemini-video-document', version:1, current:entry.current, attempts:[...lineage.attempts, ...indexes.map(i => documentAttempts[kind][i])]}; const validated = await request('validate-archive', {data:JSON.stringify(doc)}); download('informe-sintetico.gemini.json', JSON.stringify(validated.document, null, 2), 'application/json'); return {saved:true}; } catch (_) { return {error:'No se pudo guardar el documento.'}; } },
    save_attempt: (kind, index) => { const archive = attempts[kind]?.[index]; if (!archive) return Promise.resolve({error:'Intento no disponible.'}); download('resultado-sintetico.gemini.json', JSON.stringify(archive, null, 2), 'application/json'); return Promise.resolve({saved:true}); },
    open_saved_result: kind => new Promise(resolve => {
      const picker = document.createElement('input'); picker.type = 'file'; picker.accept = '.json,application/json';
      picker.onchange = async () => { try { const file = picker.files[0]; if (!file) return resolve({cancelled:true}); if (file.size > 12000000) throw Error(); const result = await request('validate-archive', {data:await file.text()}); if (result.document.current.report.sections[0].kind !== kind) throw Error(); result.document_id = register(kind, result.document.current, result.document.attempts); resolve(result); } catch (_) { resolve({error:'No se pudo leer o validar el resultado seleccionado.'}); } };
      picker.oncancel = () => resolve({cancelled:true}); picker.click();
    }),
    choose_report: kind => new Promise(resolve => { const picker = document.createElement('input'); picker.type = 'file'; picker.accept = '.json,.txt,.md'; picker.onchange = async () => { try { const f = picker.files[0]; if (!f) return resolve({cancelled:true}); if (f.size > 8000000) throw Error(); const dto = await request('import-report', {kind, data:await f.text()}); dto.document_id = register(kind,{origin:'imported',report:dto.report,result:null}); resolve(dto); } catch (_) { resolve({error:'No se pudo importar.'}); } }; picker.oncancel = () => resolve({cancelled:true}); picker.click(); }),
    choose_video: () => { input.click(); return Promise.resolve(true); },
    remove_video: () => request('remove-video'),
    update_models: () => request('models', {scenario: catalogScenario.value}),
    select_model: model => request('model', {model}),
    analyze: (prompt, options) => request('analyze', {prompt, options, scenario: scenario.value}),
    copy_result: async () => { const result = await request('export'); if (!result) return false; await navigator.clipboard.writeText(result.text); return true; },
    save_result: async () => { const result = await request('export'); if (!result) return false; download('resultado-sintetico.md', result.text, 'text/markdown'); download('resultado-sintetico.json', JSON.stringify(result.metadata, null, 2) + '\n', 'application/json'); return true; },
    profile_action: (action, id, name) => request('profile', {action, id, name})
  }};
  window.addEventListener('DOMContentLoaded', () => {
    input = document.createElement('input'); input.id = 'demo-playground-input'; input.type = 'file'; input.accept = 'video/*,.mkv,.avi,.wmv,.flv,.3gp'; input.hidden = true;
    document.body.append(input);
    clipInput = document.createElement('input'); clipInput.id = 'clip-demo-input'; clipInput.type = 'file'; clipInput.accept = '.mp4,.mov,.m4v'; clipInput.hidden = true;
    document.body.append(clipInput);
    clipInput.addEventListener('change', async () => {
      const result = await selectClip(clipInput.files[0]); clipInput.value = '';
      if (clipResolve) { clipResolve(result); clipResolve = null; }
    });
    clipInput.addEventListener('cancel', () => { if (clipResolve) { clipResolve({cancelled:true}); clipResolve = null; } });
    document.addEventListener('drop', event => {
      if (!event.target.closest('#clip-drop')) return;
      if (event.dataTransfer.files.length === 1) selectClip(event.dataTransfer.files[0]);
    }, true);
    input.addEventListener('change', async () => { await select(input.files[0]); input.value = ''; });
    const label = document.createElement('label'); label.textContent = 'Escenario sintético';
    scenario = document.createElement('select'); scenario.id = 'scenario';
    for (const [value, text] of [['success', 'Éxito'], ['partial', 'Respuesta parcial'], ['error', 'Error'], ['unavailable', 'Servicio temporalmente indisponible']]) {
      const option = document.createElement('option'); option.value = value; option.textContent = text; scenario.append(option);
    }
    label.append(scenario); document.querySelector('.fields').append(label);
    const catalogLabel = document.createElement('label');
    catalogLabel.textContent = 'Catálogo sintético';
    catalogScenario = document.createElement('select'); catalogScenario.id = 'catalog-scenario';
    for (const [value, text] of [['default', 'Helium y otros'], ['flash', 'Sin Helium'], ['text', 'Solo texto'], ['empty', 'Vacío'], ['error', 'Error']]) {
      catalogScenario.append(new Option(text, value));
    }
    catalogLabel.append(catalogScenario); document.querySelector('.fields').append(catalogLabel);
    document.getElementById('demo').textContent = 'DEMOSTRACIÓN SINTÉTICA · Solo proyectos ficticios y nombres de archivo';
    const drop = document.getElementById('drop');
    drop.addEventListener('drop', async event => { event.preventDefault(); await select(event.dataTransfer.files.length === 1 ? event.dataTransfer.files[0] : null); });
    window.dispatchEvent(new Event('pywebviewready'));
  });
})();
