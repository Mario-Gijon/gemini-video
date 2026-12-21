'use strict';
const byId = id => document.getElementById(id);
const api = () => window.pywebview.api;
let current = null;
let revision = -1;
let connected = false;
let refreshing = false;
let renderedModel = null;
let modelPending = false;
let outputState = "empty";
const compact = window.matchMedia('(max-width: 1000px)');
function collapse(value) {
  byId('shell').classList.toggle('collapsed', value);
  const button = byId('collapse');
  button.setAttribute('aria-expanded', String(!value));
  button.setAttribute('aria-label', value ? 'Expandir barra lateral' : 'Plegar barra lateral');
  button.title = button.getAttribute('aria-label');
  button.firstElementChild.textContent = value ? '⇥' : '⇤';
  button.lastElementChild.textContent = value ? 'Expandir barra' : 'Plegar barra';
}
collapse(compact.matches);
compact.addEventListener('change', event => collapse(event.matches));
byId('collapse').addEventListener('click', () => collapse(!byId('shell').classList.contains('collapsed')));

// Render a small Markdown subset using DOM nodes only. Links and images remain text.
function inline(parent, text) {
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|!?\[[^\]\n]*\]\([^\n)]*\))/g;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(document.createTextNode(text.slice(end, match.index)));
    const token = match[0];
    let node;
    if (token.startsWith('`')) {
      node = document.createElement('code'); node.textContent = token.slice(1, -1);
    } else if (token.startsWith('**')) {
      node = document.createElement('strong'); node.textContent = token.slice(2, -2);
    } else if (token.startsWith('*')) {
      node = document.createElement('em'); node.textContent = token.slice(1, -1);
    } else {
      const match = /^(!?)\[([^\]]*)\]\(/.exec(token);
      node = document.createTextNode(match ? (match[1] ? '[Imagen: ' + match[2] + ']' : match[2]) : token);
    }
    parent.append(node);
    end = match.index + token.length;
  }
  parent.append(document.createTextNode(text.slice(end)));
}
function renderMarkdown(text) {
  const fragment = document.createDocumentFragment();
  const lines = text.split('\n');
  let code = null, list = null, listType = '';
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (/^\s*```/.test(line)) {
      if (code) { code = null; } else {
        const pre = document.createElement('pre');
        code = document.createElement('code'); pre.append(code); fragment.append(pre);
      }
      list = null; continue;
    }
    if (code) { code.append(document.createTextNode(line + '\n')); continue; }
    const separator = lines[index + 1];
    if (line.includes('|') && separator && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(separator)) {
      const cells = row => row.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
      const table = document.createElement('table');
      const head = document.createElement('thead');
      const header = document.createElement('tr');
      for (const cell of cells(line)) {
        const th = document.createElement('th'); inline(th, cell); header.append(th);
      }
      head.append(header); table.append(head);
      const body = document.createElement('tbody');
      index += 2;
      while (index < lines.length && lines[index].includes('|') && lines[index].trim()) {
        const row = document.createElement('tr');
        for (const cell of cells(lines[index])) {
          const td = document.createElement('td'); inline(td, cell); row.append(td);
        }
        body.append(row); index++;
      }
      index--; table.append(body); fragment.append(table); list = null; continue;
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    const item = /^\s*([-*]|\d+\.)\s+(.+)$/.exec(line);
    const quote = /^>\s?(.*)$/.exec(line);
    if (item) {
      const type = /\d/.test(item[1]) ? 'ol' : 'ul';
      if (!list || listType !== type) {
        list = document.createElement(type); fragment.append(list); listType = type;
      }
      const li = document.createElement('li'); inline(li, item[2]); list.append(li); continue;
    }
    list = null;
    if (!line.trim()) continue;
    const node = document.createElement(heading ? 'h' + Math.min(heading[1].length, 6) : quote ? 'blockquote' : 'p');
    inline(node, heading ? heading[2] : quote ? quote[1] : line);
    fragment.append(node);
  }
  byId('output').replaceChildren(fragment);
}
function options() {
  const caps = modelCapabilities();
  const common = {model: byId('model').value};
  if (!caps || !caps.thinking_levels.length) return common;
  common.thinking = byId('thinking').value;
  if (!current.filename) return common;
  const mode = byId('mode').value;
  const raw = byId('fps').value.trim();
  return {...common, mode, resolution: byId('resolution').value,
    fps: mode === 'AGENTIC' || !raw ? null : Number(raw)};
}
function modelCapabilities() {
  return current && current.catalog.models.find(c => c.model === byId('model').value);
}
function configureModel(caps) {
  const id = caps ? caps.model : null;
  if (renderedModel === id) return;
  renderedModel = id;
  fill('mode', caps ? Object.keys(caps.modes) : [], 'AGENTIC');
  fill('thinking', caps ? caps.thinking_levels : [], 'HIGH');
  fill('resolution', caps ? caps.resolutions : [], 'HIGH');
  modeChanged();
}
function modeChanged() {
  const caps = modelCapabilities();
  const disabled = !caps || !caps.modes[byId('mode').value] || !caps.modes[byId('mode').value].fps;
  byId('fps').disabled = disabled;
  if (disabled) byId('fps').value = '';
}
function actions() {
  const caps = modelCapabilities();
  byId('analyze').disabled = !current || current.busy || !current.configured
    || modelPending || !caps || (current.filename && !caps.video) || !byId('prompt').value.trim();
}
function fill(id, values, selected) {
  byId(id).replaceChildren(...values.map(value => {
    const option = document.createElement('option');
    option.value = value; option.textContent = value; return option;
  }));
  byId(id).value = selected;
}
function apply(state) {
  current = state;
  if (!modelPending) {
    const catalog = state.catalog;
    const ids = catalog.models.map(c => c.model);
    const model = byId('model');
    if (JSON.stringify(Array.from(model.options, o => o.value)) !== JSON.stringify(ids)) {
      fill('model', ids, catalog.selected || '');
    } else {
      model.value = catalog.selected || '';
    }
    configureModel(modelCapabilities());
  }
  connected = true;
  if (state.revision !== revision) {
    revision = state.revision;
    byId('demo').hidden = !state.demo;
    byId('access').textContent = state.access;
    byId('filename').textContent = state.filename || 'Ningún vídeo seleccionado';
    byId('input-kind').textContent = state.filename ? 'Entrada de vídeo' : 'Entrada de texto';
    byId('video-help').textContent = state.filename ? 'Puedes cambiar o retirar el vídeo' : 'Vídeo opcional · Arrástralo aquí o selecciónalo';
    byId('remove-video').hidden = !state.filename;
    byId('remove-video').disabled = state.busy;
    const caps = modelCapabilities();
    const media = !!(state.filename && caps && Object.keys(caps.modes).length);
    for (const id of ['mode-field', 'resolution-field', 'fps-field']) byId(id).hidden = !media;
    byId('thinking-field').hidden = !(caps && caps.thinking_levels.length);
    if (state.filename && caps && !caps.video) {
      byId('video-help').textContent = 'Este modelo solo admite texto aquí. Retira el vídeo o elige otro modelo.';
    }
    byId('update-models').disabled = !state.configured || state.catalog.loading || state.busy;
    byId('model-status').textContent = state.catalog.status || (state.catalog.loaded
      ? 'Catálogo del proyecto cargado.' : 'Modelo predeterminado disponible sin consultar el catálogo.');
    byId('prompt').placeholder = state.filename ? 'Describe qué quieres analizar en el vídeo…' : 'Escribe una instrucción…';
    byId('status').textContent = state.status;
    byId('choose').disabled = state.busy;
    byId('settings').disabled = false;
    const edit = byId('edit-project').value;
    for (const id of ['project', 'edit-project']) {
      const el = byId(id); const chosen = id === 'project' ? state.selected : edit;
      el.replaceChildren(new Option('Selecciona un proyecto', ''), ...state.profiles.map(p => new Option(p.name, p.id)));
      el.value = chosen || '';
    }
    for (const id of ['model', 'mode', 'thinking', 'resolution', 'prompt']) byId(id).disabled = state.busy;
    byId('fps').disabled = state.busy || !media || !(caps.modes[byId('mode').value] || {}).fps;
    byId('copy').disabled = !state.result;
    byId('save').disabled = !state.result;
    if (state.result) {
      renderMarkdown(state.result.text);
      outputState = 'result';
      byId('metrics').textContent = state.result.metrics;
      const warnings = [];
      if (state.result.partial) warnings.push('Respuesta parcial · Se alcanzó MAX_TOKENS. No se reintentará automáticamente.');
      if (state.result.cleanup_failed) warnings.push('No se pudo eliminar el archivo remoto.');
      byId('warning').textContent = warnings.join('\n');
      byId('warning').hidden = !warnings.length;
    } else if (state.busy) {
      byId('output').textContent = 'Esperando la respuesta…';
      outputState = 'waiting';
      byId('metrics').textContent = 'Esperando datos de uso.';
      byId('warning').hidden = true;
    } else if (outputState !== 'empty') {
      byId('output').textContent = 'No hay una respuesta disponible.';
      byId('metrics').textContent = 'Sin datos de uso.';
      byId('warning').hidden = true;
      outputState = 'empty';
    }
  }
  actions();
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try { apply(await api().state()); }
  catch (_) { byId('status').textContent = 'Se perdió la conexión con la interfaz.'; }
  finally { refreshing = false; }
}
async function invoke(operation) {
  try { await operation(); await refresh(); }
  catch (_) { byId('status').textContent = 'No se pudo completar la operación.'; }
}
function analyze() {
  if (byId('analyze').disabled) return;
  const fps = byId('fps');
  if (current.filename && !fps.disabled && fps.value && (!fps.checkValidity() || Number(fps.value) <= 0)) {
    byId('status').textContent = 'FPS debe ser mayor que 0 y hasta 24.';
    fps.focus(); return;
  }
  invoke(() => api().analyze(byId('prompt').value, options()));
}
byId('mode').addEventListener('change', modeChanged);
byId('model').addEventListener('change', async () => {
  const model = byId('model').value;
  modelPending = true; actions();
  try {
    await api().select_model(model);
    const state = await api().state();
    modelPending = false;
    revision = -1; apply(state);
  } catch (_) {
    modelPending = false;
    byId('status').textContent = 'No se pudo seleccionar el modelo.';
    await refresh();
  }
});
byId('update-models').addEventListener('click', () => invoke(() => api().update_models()));
byId('prompt').addEventListener('input', actions);
byId('prompt').addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); analyze(); }
});
byId('analyze').addEventListener('click', analyze);
byId('choose').addEventListener('click', () => invoke(() => api().choose_video()));
byId('remove-video').addEventListener('click', () => invoke(() => api().remove_video()));
byId('copy').addEventListener('click', () => invoke(() => api().copy_result()));
byId('save').addEventListener('click', () => invoke(() => api().save_result()));
const dialog = byId('settings-dialog');
function profileError(code) {
  return ({
    key_empty: 'Introduce una clave para continuar.',
    key_format: 'No se recibió una clave de texto válida.',
    storage_permissions: 'No se pudo acceder al almacenamiento privado. Revisa sus permisos y disponibilidad.',
    profile_state: 'No se pudo actualizar el proyecto. Revisa los datos y el estado de los proyectos.'
  })[code] || 'No se pudo actualizar el proyecto.';
}
byId('project').addEventListener('change', async () => {
  let error = '';
  try {
    const ok = await api().profile_action('select', byId('project').value || null, null, null);
    if (!ok) error = profileError((await api().state()).profile_error);
  }
  catch (_) { error = 'No se pudo seleccionar el proyecto.'; }
  revision = -1; await refresh();
  if (error) byId('status').textContent = error;
});
byId('settings').addEventListener('click', () => {
  const demo = current && current.demo;
  byId('key-label').hidden = !!demo;
  byId('replace-key').hidden = !!demo;
  byId('settings-help').textContent = demo ? 'Usa solo nombres ficticios. No introduzcas claves ni datos reales; la simulación vive solo en memoria.' : 'Copia el nombre manualmente desde AI Studio. La clave se guarda de forma privada en este equipo.';
  byId('key-status').textContent = '';
  dialog.showModal();
});
byId('close-settings').addEventListener('click', () => dialog.close());
dialog.addEventListener('close', () => { byId('key').value = ''; });
byId('settings-form').addEventListener('submit', event => event.preventDefault());
for (const [button, action] of [['add-project','add'], ['rename-project','rename'], ['replace-key','replace'], ['delete-project','delete']]) {
  byId(button).addEventListener('click', async () => {
    const id = byId('edit-project').value || null;
    const name = byId('project-name').value;
    const key = byId('key').value;
    byId('key').value = '';
    if (action === 'delete' && (!id || !window.confirm('¿Eliminar este proyecto y su clave?'))) return;
    try {
      const ok = await api().profile_action(action, id, name, current.demo ? null : key);
      const state = await api().state();
      byId('key-status').textContent = ok ? 'Proyecto actualizado.' : profileError(state.profile_error);
      if (ok) { byId('project-name').value = ''; await refresh(); }
    } catch (_) { byId('key-status').textContent = 'No se pudo actualizar el proyecto.'; }
  });
}
const drop = byId('drop');
for (const name of ['dragenter', 'dragover']) drop.addEventListener(name, () => drop.classList.add('over'));
for (const name of ['dragleave', 'drop']) drop.addEventListener(name, () => drop.classList.remove('over'));
// Prevent WebKit from navigating to dropped content anywhere in the document.
document.addEventListener('dragover', event => event.preventDefault());
document.addEventListener('drop', event => event.preventDefault());
window.addEventListener('pywebviewready', () => { refresh(); setInterval(refresh, 300); });
