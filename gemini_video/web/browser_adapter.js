/* Explicitly loaded only by --browser-demo. File bytes never leave the browser. */
'use strict';
(() => {
  const request = async (route, body = {}) => {
    const response = await fetch('/api/' + route, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), credentials: 'omit'});
    if (!response.ok) throw new Error('Demo request failed');
    return response.json();
  };
  let input, scenario, catalogScenario;
  let selectedKind = null, clipSelected = false, clipVerified = false, clipResult = null, clipBusy = false, reportResults = {};
  const select = file => request('select', {name: file ? file.name : '', type: file ? file.type : ''});
  const download = (name, content, type) => {
    const url = URL.createObjectURL(new Blob([content], {type}));
    const link = document.createElement('a');
    link.href = url; link.download = name; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  window.pywebview = {api: {
    state: () => request('state'),
    media_state: kind => Promise.resolve({filename: kind === selectedKind && clipSelected ? 'video-sintetico.mp4' : null, duration: clipSelected && kind === selectedKind ? (kind === 'partidos' ? 2700 : 180) : null, verified: kind === selectedKind && clipVerified, busy: false, status: 'Vídeo sintético simulado; reproducción y recorte disponibles en escritorio.'}),
    choose_media: kind => { if (clipBusy) return Promise.resolve({error:'Análisis en curso.'}); if (!['clip', 'partidos', 'jugador'].includes(kind)) return Promise.resolve({error:'Disponible solo en escritorio.'}); selectedKind = kind; clipSelected = true; clipVerified = false; return window.pywebview.api.media_state(kind); },
    verify_media: (kind, value) => { clipVerified = kind === selectedKind && clipSelected && value; return Promise.resolve(kind === selectedKind && clipSelected); },
    analyze_clip: (context, instruction, options) => window.pywebview.api.analyze_report('clip', context, instruction, options),
    analyze_report: async (kind, context, instruction, options, half, identity) => {
      if (!clipSelected || selectedKind !== kind || clipBusy || (kind === 'partidos' && !['first', 'second'].includes(half)) || (kind === 'jugador' && !identity?.name.trim())) return false;
      clipBusy = true; clipResult = null; delete reportResults[kind];
      const chosen = scenario.value;
      setTimeout(async () => {
        if (chosen === 'error') clipResult = {error:'Error sintético de generación.', project:'Proyecto sintético', model:options.model, filename:'video-sintetico.mp4'};
        else if (chosen === 'partial') clipResult = {dto: {report: {version:1, sections:[{id:'synthetic-partial', kind, partial:true, source_text:'Respuesta sintética truncada: {', limitations:['Respuesta incompleta.']}]}, by_id:{}}, finish_reason:'MAX_TOKENS', model:options.model, project:'Proyecto sintético', filename:'video-sintetico.mp4'};
        else {
          const dto = await request('report-fixture', {kind});
          if (kind === 'partidos' && half === 'second') {
            dto.report.sections[0].context = 'Ejemplo sintético · Segunda mitad seleccionada; equipos y acciones inventados.';
            dto.report.sections[0].events.forEach(event => delete event.game_clock);
          }
          clipResult = {dto, finish_reason:'STOP', model:options.model, project:'Proyecto sintético', filename:'video-sintetico.mp4'};
        }
        reportResults[kind] = clipResult; clipBusy = false;
      }, 400);
      return true;
    },
    clip_result: () => Promise.resolve({busy:clipBusy, result:clipResult}),
    report_result: kind => Promise.resolve({busy:clipBusy && selectedKind === kind, result:reportResults[kind]}),
    play_media: () => Promise.resolve(false),
    stop_media: () => Promise.resolve(false),
    trim_media: () => Promise.resolve({error: 'Disponible solo en la aplicación de escritorio.'}),
    cancel_trim: () => Promise.resolve(false),
    save_player_card: async (report, identity) => { const result = await request('player-card', {report, identity}); if (result.svg) { download('jugador.svg', result.svg, 'image/svg+xml'); return {saved:true}; } return {error:'No se pudo generar la tarjeta.'}; },
    report_fixture: kind => request('report-fixture', {kind}),
    choose_report: () => Promise.resolve({error: 'La importación solo está disponible en la aplicación de escritorio.'}),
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
    input = document.createElement('input'); input.type = 'file'; input.accept = 'video/*,.mkv,.avi,.wmv,.flv,.3gp'; input.hidden = true;
    document.body.append(input);
    input.addEventListener('change', async () => { await select(input.files[0]); input.value = ''; });
    const label = document.createElement('label'); label.textContent = 'Escenario sintético';
    scenario = document.createElement('select'); scenario.id = 'scenario';
    for (const [value, text] of [['success', 'Éxito'], ['partial', 'Respuesta parcial'], ['error', 'Error']]) {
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
