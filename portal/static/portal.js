'use strict';

const $ = id => document.getElementById(id);
const views = {
  configuration: ['Administración', ''],
  debug: ['Diagnóstico', ''],
  visits: ['Visitas', ''],
  overview: ['¿Cómo está Arby?', ''],
  audio: ['Sonido', ''],
  experience: ['Experiencia', ''],
  content: ['Contexto y frases', ''],
  tests: ['Probar Arby', ''],
  network: ['Conexión', ''],
  system: ['Encender y apagar', ''],
};

function icon(name) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  node.setAttribute('class', 'icon');
  node.setAttribute('viewBox', '0 0 24 24');
  node.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#icon-${name}`);
  node.append(use);
  return node;
}
const componentIcons = {trill: 'hand', microphone: 'mic', speaker: 'sound', eyes: 'eyes', strip: 'light'};
const componentNames = {trill: 'Toques', microphone: 'Micrófono', speaker: 'Altavoz', eyes: 'Ojos', strip: 'Tira de luces'};
const stateLabels = {ready: 'Listo', disabled: 'Desactivado', error: 'Revisar', unknown: 'Sin datos'};
let currentRole = null;
let configurationDirty = false, configurationLoaded = false, globalSaving = false;
let baseApplyPending = false, eventApplyPending;
let csrf = '', dirty = false, filled = false, latest = null, timer = null;
let noticeTimer, refreshing = false, audioLoading = false, audioDevices = [];
let audioDraft = {input: null, output: null}, audioInventory = null;
let audioChecked = 0;
let demoCatalog = [], networkLoaded = false, powerMessage = '', powerUntil = 0;

const mobileMenu = window.matchMedia('(max-width: 760px)');
function setMenu(open, restoreFocus = true) {
  open = open && mobileMenu.matches;
  document.body.classList.toggle('menu-open', open);
  $('menu-open').setAttribute('aria-expanded', String(open));
  $('menu-backdrop').hidden = !open;
  const sidebar = $('portal-sidebar');
  sidebar.inert = mobileMenu.matches && !open;
  document.querySelector('main').inert = open;
  document.querySelector('.mobile-header').inert = open;
  if (open) {
    sidebar.setAttribute('role', 'dialog');
    sidebar.setAttribute('aria-modal', 'true');
    $('menu-close').focus();
  } else {
    sidebar.removeAttribute('role');
    sidebar.removeAttribute('aria-modal');
    if (restoreFocus && mobileMenu.matches) $('menu-open').focus();
  }
}
$('menu-open').addEventListener('click', () => setMenu(true));
$('menu-close').addEventListener('click', () => setMenu(false));
$('menu-backdrop').addEventListener('click', () => setMenu(false));
document.querySelectorAll('[data-nav], .sidebar .brand').forEach(link => {
  link.addEventListener('click', () => setMenu(false));
});
document.addEventListener('keydown', event => {
  if (!document.body.classList.contains('menu-open')) return;
  if (event.key === 'Escape') setMenu(false);
  if (event.key === 'Tab') {
    const items = [...$('portal-sidebar').querySelectorAll('a[href], button:not(:disabled)')];
    const first = items[0], last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }
});
mobileMenu.addEventListener('change', () => setMenu(false, false));
setMenu(false, false);

function notice(message, error = false) {
  $('notice').textContent = message;
  $('notice').classList.toggle('error', error);
  $('notice').hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => $('notice').hidden = true, 10000);
}

async function api(url, method = 'GET', data, retried = false) {
  const response = await fetch(url, {
    method,
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
    body: data === undefined ? undefined : JSON.stringify(data),
    signal: AbortSignal.timeout(url === '/api/bluetooth/connect' ? 60000 : 40000),
  });
  const payload = await response.json().catch(() => ({error: 'Respuesta inesperada. Recarga la página.'}));
  if (!response.ok) {
    if (response.status === 401 && url !== '/api/login') showLogin();
    if (!retried && response.status === 403 && payload.code === 'csrf_mismatch') {
      const info = await api('/api/session');
      csrf = info.csrf;
      if (info.authenticated || url === '/api/login') {
        return api(url, method, data, true);
      }
      showLogin();
      throw new Error('Introduce la clave de soporte para continuar.');
    }
    throw new Error(payload.error || 'No se pudo completar la acción.');
  }
  return payload;
}

function showLogin() {
  configurationDirty = false;
  configurationLoaded = false;
  currentRole = null;
  $('configuration-fields').replaceChildren();
  setMenu(false, false);
  clearInterval(timer);
  $('login').hidden = false;
  $('portal').hidden = true;
}

async function showPortal() {
  const session = await api('/api/session');
  csrf = session.csrf;
  currentRole = session.role;
  configurationLoaded = false;
  configurationDirty = false;
  contentLoaded = false;
  contentDirty = false;
  baseContentDirty = false;
  baseApplyPending = false;
  eventApplyPending = undefined;
  document.querySelectorAll('[data-admin]').forEach(node => {
    node.hidden = currentRole !== 'admin';
    node.querySelectorAll('input, select, button').forEach(input => input.disabled = currentRole !== 'admin');
  });
  $('login').hidden = true;
  $('portal').hidden = false;
  filled = false;
  dirty = false;
  latest = null;
  audioInventory = null;
  powerMessage = '';
  await refresh();
  navigate();
  clearInterval(timer);
  timer = setInterval(refresh, 3000);
}

function currentView() {
  const value = location.hash.slice(1);
  return Object.hasOwn(views, value) && (currentRole === 'admin' || !['debug', 'configuration'].includes(value)) ? value : 'overview';
}

function navigate() {
  const view = currentView();
  document.querySelectorAll('[data-view]').forEach(node => node.hidden = node.dataset.view !== view);
  document.querySelectorAll('[data-nav]').forEach(node => {
    if (node.dataset.nav === view) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });
  $('page-title').textContent = views[view][0];
  $('page-description').textContent = views[view][1];
  document.title = `${views[view][0]} · Arby`;
  pendingLabel();
  if (!$('portal').hidden) {
    if (view === 'configuration') loadUsers().catch(error => notice(error.message, true));
    if (view === 'configuration' && !configurationLoaded) loadConfiguration().catch(error => notice(error.message, true));
    if (view === 'visits') loadVisits().catch(error => { $('visits-summary').textContent = error.message; });
    if (view === 'content' && !contentLoaded) loadContent().catch(error => { $('content-status').textContent = error.message; });
    if (currentRole === 'admin' && view === 'audio' && (!audioInventory || Date.now() - audioChecked > 3000)) loadAudio().catch(error => notice(error.message, true));
    if (view === 'network') loadBluetooth(false).catch(error => notice(error.message, true));
    if (view === 'network' && !networkLoaded) $('refresh-network').click();
  }
}
window.addEventListener('hashchange', navigate);

function confirmAction(title, text, danger = false) {
  const dialog = $('confirmation');
  $('confirm-title').textContent = title;
  $('confirm-text').textContent = text;
  $('confirm-ok').classList.toggle('danger', danger);
  dialog.returnValue = '';
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok'), {once: true}));
}

async function guarded(button, action) {
  button.disabled = true;
  try { await action(); }
  catch (error) { notice(error.message || 'Se perdió la conexión con el portal.', true); }
  finally { button.disabled = Boolean(powerMessage && !powerUntil); updateTestButtons(); }
}

function pendingSections() {
  return [dirty && 'Sonido, Experiencia y Contexto y frases', configurationDirty && 'Administración',
    (baseContentDirty || baseApplyPending) && 'Base de Arby',
    (contentDirty || eventApplyPending !== undefined) && 'Perfil de evento'].filter(Boolean);
}
function pendingLabel() {
  const sections = pendingSections();
  $('pending').textContent = globalSaving ? 'Guardando los cambios de todas las pantallas…' : sections.length ?
    `Pendiente: ${sections.join(' · ')}.` :
    latest?.runtime.pending_changes ? 'Todo guardado. Falta aplicar los cambios.' : 'Sin cambios pendientes.';
  $('save-title').textContent = 'Guardado general';
  $('savebar').hidden = !globalSaving && !sections.length && !latest?.runtime.pending_changes &&
    !['audio', 'experience', 'configuration', 'content'].includes(currentView());
}

function fill(data) {
  const controls = {...data.defaults, ...data.runtime.effective?.controls, ...data.saved.controls};
  const ambient = data.saved.ambient;
  $('mode').value = ambient.mode;
  $('phrases-enabled').checked = ambient.phrases_enabled !== false;
  $('gesture-min').value = ambient.gesture_min_seconds;
  $('gesture-max').value = ambient.gesture_max_seconds;
  $('invitation-min').value = ambient.invitation_min_seconds;
  $('invitation-max').value = ambient.invitation_max_seconds;
  $('voice-on').checked = !controls.mute;
  $('trill-enabled').checked = Boolean(controls.trill);
  $('playback-volume').value = controls.playback_volume ?? 100;
  updateVolumeLabel();
  $('rate').value = parseInt(controls.rate, 10);
  $('gain').value = controls.mic_gain_db;
  $('mic-channel').value = controls.mic_channel || 'left';
  $('matrix-brightness').value = controls.matrix_brightness;
  $('strip-brightness').value = controls.strip_brightness;
  audioDraft = structuredClone(data.saved.audio || {input: null, output: null});
  renderAudio();
  filled = true;
  readOutputVolume();
}

function updateVisibility(runtime) {
  const capabilities = runtime.capabilities || {};
  $('eyes-control').hidden = capabilities.eyes === false;
  $('strip-control').hidden = capabilities.strip === false;
  $('intervals').hidden = $('mode').value !== 'evento';
  $('light-hint').textContent = capabilities.eyes === false && capabilities.strip === false ?
    'No hay iluminación física activada en este perfil.' : 'Un brillo moderado suele ser más cómodo en interiores.';
}

function renderComponents(runtime, okay) {
  const list = $('components');
  for (const [key, name] of Object.entries(componentNames)) {
    const component = runtime.components?.[key] || {state: 'unknown', detail: 'Esperando información de Arby.'};
    const state = okay ? component.state : component.state === 'disabled' ? 'disabled' : 'unknown';
    let card = list.querySelector(`[data-component="${key}"]`);
    if (!card) {
      card = document.createElement('article');
      card.className = 'card';
      card.dataset.component = key;
      const heading = document.createElement('div');
      heading.className = 'card-head';
      const title = document.createElement('strong');
      title.textContent = name;
      heading.append(title, document.createElement('span'));
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = 'Ver detalle';
      details.append(summary, document.createElement('p'));
      card.append(icon(componentIcons[key]), heading, details);
      list.append(card);
    }
    card.dataset.state = state;
    const badge = card.querySelector('.card-head span');
    badge.className = `badge ${state}`;
    badge.textContent = stateLabels[state] || stateLabels.unknown;
    card.querySelector('details p').textContent = okay || state === 'disabled' ? component.detail : 'Sin comprobación actual. Revisa Arby antes de probar.';
  }
}

function renderActivity(runtime, okay) {
  const mic = okay && runtime.capabilities?.microphone ?
    `Micrófono: ${runtime.microphone_activity ? 'detectando actividad o procesando' : 'en espera'}` : 'Micrófono: sin actividad confirmada';
  const touch = okay && runtime.components?.trill?.state === 'disabled' ? 'Lectura de sensores Trill desactivada.' : okay && runtime.last_touch ?
    `Último toque: ${runtime.last_touch.zone} · canal ${runtime.last_touch.channel} · ${new Date(runtime.last_touch.at * 1000).toLocaleTimeString()}` :
    'Sin toques recientes confirmados.';
  for (const id of ['mic-activity', 'audio-mic-activity', 'test-mic-activity']) $(id).textContent = mic;
  for (const id of ['touch-activity', 'test-touch-activity']) $(id).textContent = touch;
  const rms = okay ? Number(runtime.microphone_level || 0) : 0;
  const level = rms > 0 ? Math.min(100, Math.max(0, 100 + 20 * Math.log10(rms))) : 0;
  for (const id of ['overview-meter', 'audio-meter', 'test-meter']) { $(id).value = level; $(id).textContent = Math.round(level); }
  for (const role of ['input', 'output']) {
    const active = runtime.audio_active?.[role];
    $(`${role}-active`).textContent = !okay ? 'En uso: sin confirmar.' : active ? `En uso: ${audioDeviceName(active)}` : 'En uso: configuración instalada.';
  }
}

function renderDemos(tests) {
  if (demoCatalog.length) return;
  demoCatalog = tests;
  for (const test of tests) {
    const button = document.createElement('button');
    button.className = 'demo-button';
    button.dataset.test = test.id;
    button.setAttribute('aria-describedby', 'tests-availability');
    const title = document.createElement('strong');
    title.textContent = test.label;
    const detail = document.createElement('span');
    detail.textContent = test.requires.includes('speaker') ? 'Escuchar' : test.requires.includes('strip') ? 'Luz · 3 s' : 'Ojos · 3 s';
    button.append(icon(test.requires.includes('speaker') ? 'sound' : test.requires.includes('strip') ? 'light' : 'eyes'), title, detail);
    button.addEventListener('click', () => guarded(button, async () => {
      if (dirty || latest?.runtime.pending_changes) notice('La prueba usa los ajustes actualmente aplicados.');
      await api('/api/tests', 'POST', {kind: test.id});
      $('test-result').textContent = 'Prueba solicitada…';
      await refresh();
    }));
    $('demo-buttons').append(button);
  }
}

function updateTestButtons() {
  const runtime = latest?.runtime;
  const ready = runtime?.fresh && runtime.state === 'ready' && !powerMessage;
  const running = latest?.commands.some(command => ['pending', 'running'].includes(command.state) && command.kind !== 'cancel');
  const visitorBusy = runtime?.visitor_busy ?? runtime?.busy;
  const blocked = powerMessage ? 'Las pruebas no están disponibles durante el reinicio o apagado.' :
    !runtime?.fresh ? 'Sin conexión con Arby.' :
    runtime.state !== 'ready' ? `Arby no está listo (${runtime.state}). Revisa el estado en Resumen o Depuración.` :
    running ? 'Hay una demostración solicitada. Puedes detenerla o esperar a que termine.' :
    visitorBusy ? 'Arby está atendiendo una conversación. Espera a que termine para probar.' : '';
  $('tests-availability').textContent = blocked || 'Listo para probar.';
  for (const definition of demoCatalog) {
    const button = document.querySelector(`[data-test="${definition.id}"]`);
    const unavailable = definition.requires.filter(key => runtime?.capabilities?.[key] !== true);
    const names = unavailable.map(key => componentNames[key] || key).join(', ');
    const reason = blocked || (unavailable.length ? `No disponible: ${names}. Revisa los componentes y los ajustes aplicados.` : '');
    if (button) {
      button.disabled = !ready || visitorBusy || running || unavailable.length > 0;
      button.title = reason;
      button.querySelector('span').textContent = (!blocked && reason) || (definition.requires.includes('speaker') ? 'Escuchar' : definition.requires.includes('strip') ? 'Luz · 3 s' : 'Ojos · 3 s');
    }
  }
  $('cancel-test').disabled = !ready || !running;
}

async function refresh() {
  if (refreshing || globalSaving) return;
  refreshing = true;
  try {
    const data = await api('/api/status');
    latest = data;
    if (contentLoaded) renderContentActive();
    const runtime = data.runtime;
    const okay = runtime.fresh && runtime.state === 'ready';
    $('connection').textContent = powerMessage && !powerUntil ? 'Apagado solicitado' : 'Portal conectado';
    $('summary').classList.toggle('error', !okay);
    if (powerMessage && powerUntil && Date.now() > powerUntil) powerMessage = '';
    $('summary').textContent = powerMessage || (!runtime.fresh ? 'Sin conexión con Arby. Comprueba que esté encendido.' :
      runtime.state === 'starting' ? 'Arby está iniciando…' : runtime.state === 'error' ? 'Arby necesita atención. Revisa los componentes.' :
      runtime.state === 'stopped' ? 'Arby está detenido. Ve a Encender y apagar.' : runtime.busy ?
      'Arby está conversando.' : 'Arby está listo.');
    $('mode-label').textContent = runtime.effective?.ambient?.mode === 'evento' ? 'Modo evento' :
      runtime.effective?.ambient?.mode === 'oficina' ? 'Modo oficina' : 'Modo sin confirmar';
    $('updated').textContent = runtime.fresh ? 'Actualizado ahora' : 'Sin actualizar';
    renderComponents(runtime, okay);
    renderActivity(runtime, okay);
    renderDebug(runtime);
    if (!filled && !dirty) fill(data);
    updateVisibility(runtime);
    renderDemos(data.tests || []);
    updateTestButtons();
    pendingLabel();
    if (data.commands[0]) $('test-result').textContent = data.commands[0].message;
    if (currentView() === 'visits') await loadVisits();
    if (currentView() === 'content' && contentLoaded && Date.now() - schedulesChecked > 10000) {
      await loadSchedules().catch(error => { $('schedule-status').textContent = error.message; });
    }
    if (currentRole === 'admin' && currentView() === 'audio' && Date.now() - audioChecked > 10000) {
      await loadAudio().catch(error => { $('audio-discovery').textContent = error.message; });
    } else if (currentRole === 'comercial' && currentView() === 'audio' && Date.now() - audioChecked > 10000) {
      audioChecked = Date.now();
      await readOutputVolume();
    }
  } catch (error) {
    $('connection').textContent = 'Sin conexión';
    $('summary').textContent = powerMessage || 'Sin conexión. Reintentando…';
    $('summary').classList.add('error');
    if (latest) { latest.runtime.fresh = false; renderDebug(latest.runtime); renderComponents(latest.runtime, false); renderActivity(latest.runtime, false); }
    updateTestButtons();
  } finally { refreshing = false; }
}

function sameIdentity(left, right) {
  return left && right && Object.keys(left).every(key => left[key] === right[key]);
}

function audioDeviceName(device) {
  const name = device.name || 'Dispositivo de audio';
  if (/Headphones/i.test(name)) return 'Audífonos · Jack';
  if (/vc4_hdmi|MAI PCM/i.test(name)) return 'Audio HDMI';
  if (/voiceHAT/i.test(name)) return 'Tarjeta de voz Google';
  const connection = device.identity?.driver === 'snd-usb-audio' ? 'USB' :
    /Bluetooth/i.test(device.detail || '') ? 'Bluetooth' : '';
  return connection ? `${name} · ${connection}` : name;
}

function renderAudio() {
  $('audio-device-details').replaceChildren();
  for (const role of ['input', 'output']) {
    const select = $(`${role}-device`);
    select.replaceChildren(new Option('Usar configuración instalada', ''));
    const devices = audioDevices.filter(item => item.role === role);
    for (const device of devices) {
      const label = audioDeviceName(device);
      const duplicates = devices.filter(item => audioDeviceName(item) === label);
      select.add(new Option(duplicates.length > 1 ? `${label} (${duplicates.indexOf(device) + 1})` : label, device.id));
      const detail = document.createElement('p');
      detail.textContent = `${role === 'input' ? 'Micrófono' : 'Altavoz'}: ${device.name} · ${device.detail}`;
      $('audio-device-details').append(detail);
    }
    const draft = audioDraft[role];
    const exact = audioDevices.find(device => device.role === role && sameIdentity(draft, device.identity));
    const isSaved = sameIdentity(draft, latest?.saved.audio?.[role]);
    const matching = exact || (isSaved && audioDevices.find(device => device.id === audioInventory?.preferred[role]?.id));
    if (draft && !matching) select.add(new Option(`No conectado · ${draft.name}`, '__saved__'));
    select.value = draft ? matching ? matching.id : '__saved__' : '';
    const message = !draft ? 'Sin selección en el panel. Se conserva la configuración instalada.' : matching ?
      `Seleccionado: ${audioDeviceName(matching)}.` :
      (isSaved ? audioInventory?.preferred[role]?.message : null) || 'El predeterminado no está conectado. Conéctalo o elige otro.';
    $(`${role}-preference`).textContent = message;
    $(`${role}-preference`).classList.toggle('unavailable', Boolean(draft && !matching));
  }
}

async function loadAudio() {
  if (audioLoading) return;
  audioLoading = true;
  $('refresh-audio').disabled = true;
  try {
    audioInventory = await api('/api/audio/devices');
    audioDevices = audioInventory.devices;
    audioChecked = Date.now();
    $('audio-discovery').textContent = audioDevices.length ? `${audioDevices.length} dispositivos disponibles` : audioInventory.message;
    renderAudio();
    await readOutputVolume();
  } finally { audioLoading = false; $('refresh-audio').disabled = false; }
}

$('refresh-audio').addEventListener('click', () => loadAudio().catch(error => notice(error.message, true)));
for (const role of ['input', 'output']) {
  $(`${role}-device`).addEventListener('change', event => {
    const device = audioDevices.find(item => item.id === event.target.value && item.role === role);
    if (event.target.value === '__saved__') return;
    audioDraft[role] = device ? structuredClone(device.identity) : null;
    if (role === 'output') {
      volumeGeneration++;
      clearTimeout(volumeTimer);
      volumeTimer = null;
      volumeQueued = false;
      readOutputVolume();
    }
    dirty = true;
    renderAudio();
    pendingLabel();
  });
}

function visitsQuery() {
  const query = new URLSearchParams();
  if ($('visits-start').value) query.set('start', $('visits-start').value);
  if ($('visits-end').value) query.set('end', $('visits-end').value);
  if ($('visits-event').value) query.set('event', $('visits-event').value);
  return query.toString();
}
async function loadVisits() {
  try {
    const query = visitsQuery();
    const data = await api(`/api/visits?${query}`);
    const selectedEvent = $('visits-event').value;
    $('visits-event').replaceChildren(new Option('Todos los eventos', ''),
      ...(data.events || []).map(event => new Option(event.name, event.id)));
    $('visits-event').value = selectedEvent;
    $('visits-export').href = `/api/visits/export.csv?${query}`;
    $('visits-summary').textContent = `${data.total} visitas · ${data.messages} mensajes.` +
      (data.incomplete ? ' Conteo incompleto: hubo fallos de almacenamiento.' : '') +
      (data.error ? ` ${data.error}` : '');
    $('visits-summary').classList.toggle('error', data.incomplete);
    $('visits-rows').replaceChildren();
    const format = value => value ? new Date(value).toLocaleString('es-CO', {timeZone: 'America/Bogota'}) : '—';
    const reasons = {timeout: 'Finalizada', shutdown: 'Cierre del programa', interrupted: 'Interrumpida'};
    for (const visit of data.visits) {
      const row = document.createElement('tr');
      for (const value of [visit.event_name || 'Sin evento asignado', format(visit.started_at), format(visit.last_activity_at), format(visit.ended_at),
        reasons[visit.close_reason] || 'Activa', visit.messages]) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      $('visits-rows').append(row);
    }
    if (!data.visits.length) $('visits-summary').textContent += ' Sin visitas en este período.';
  } catch (error) {
    $('visits-rows').replaceChildren();
    $('visits-summary').textContent = `Conteo no disponible: ${error.message}`;
    throw error;
  }
}
$('visits-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded(event.submitter, loadVisits);
});

$('login-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded(event.submitter, async () => {
    const result = await api('/api/login', 'POST', {password: $('password').value, username: $('username').value});
    $('password').value = '';
    csrf = result.csrf;
    await showPortal();
  });
});
$('logout').addEventListener('click', () => guarded($('logout'), async () => {
  await api('/api/logout', 'POST', {});
  const result = await api('/api/session');
  csrf = result.csrf;
  dirty = false;
  filled = false;
  showLogin();
}));
function updateVolumeLabel() {
  $('playback-volume-value').textContent = `${$('playback-volume').value} %`;
}
let volumeTimer;
let volumeApplying = false;
let volumeQueued = false;
let volumeGeneration = 0;
function showOutputVolume(result) {
  $('playback-volume').value = Math.min(100, result.volume);
  $('playback-volume-value').textContent = `${result.volume} %`;
  const channels = result.channels.some(level => level !== result.channels[0])
    ? ` Canales: ${result.channels.join(' / ')} %.` : '';
  $('volume-hint').textContent = `${result.muted ? 'Silenciado' : 'Volumen actualizado'}.${channels}`;
}
async function readOutputVolume() {
  if (volumeApplying || volumeTimer) return;
  const generation = volumeGeneration;
  const payload = currentRole === 'admin' ? {output: audioDraft.output} : {};
  try {
    const result = await api('/api/audio/volume', 'POST', payload);
    if (generation === volumeGeneration && !volumeApplying && !volumeTimer) showOutputVolume(result);
  } catch (error) {
    if (generation === volumeGeneration && !volumeApplying && !volumeTimer) {
      $('volume-hint').textContent = `Volumen real sin confirmar. ${error.message}`;
    }
  }
}
async function applyOutputVolume() {
  volumeQueued = true;
  if (volumeApplying) return;
  volumeApplying = true;
  try {
    while (volumeQueued) {
      volumeQueued = false;
      const payload = {volume: Number($('playback-volume').value)};
      const generation = volumeGeneration;
      if (currentRole === 'admin') payload.output = audioDraft.output;
      $('volume-hint').textContent = 'Aplicando volumen…';
      try {
        const result = await api('/api/audio/volume', 'PUT', payload);
        if (generation === volumeGeneration) showOutputVolume(result);
      } catch (error) {
        if (generation === volumeGeneration) $('volume-hint').textContent = error.message;
      }
    }
  } finally { volumeApplying = false; }
}
$('playback-volume').addEventListener('input', () => {
  volumeGeneration++;
  updateVolumeLabel();
  clearTimeout(volumeTimer);
  volumeTimer = setTimeout(() => { volumeTimer = null; applyOutputVolume(); }, 250);
});
for (const [id, delta] of [['volume-down', -10], ['volume-up', 10]]) {
  $(id).addEventListener('click', () => {
    const slider = $('playback-volume');
    slider.value = Math.max(0, Math.min(100, Number(slider.value) + delta));
    slider.dispatchEvent(new Event('input', {bubbles: true}));
  });
}
for (const id of ['settings-form', 'ambient-content-form']) $(id).addEventListener('input', () => {
  dirty = true;
  pendingLabel();
  updateVisibility(latest?.runtime || {});
});
function basicSettingsPayload() {
  const value = id => Number($(id).value);
  const rate = value('rate');
  const payload = {
    ambient: {mode: $('mode').value, phrases_enabled: $('phrases-enabled').checked, gesture_min_seconds: value('gesture-min'), gesture_max_seconds: value('gesture-max'),
      invitation_min_seconds: value('invitation-min'), invitation_max_seconds: value('invitation-max')},
    controls: {trill: $('trill-enabled').checked, mute: !$('voice-on').checked, rate: `${rate >= 0 ? '+' : ''}${rate}%`, playback_volume: value('playback-volume'), mic_gain_db: value('gain'),
      mic_channel: $('mic-channel').value, matrix_brightness: value('matrix-brightness'), strip_brightness: value('strip-brightness')},
    audio: audioDraft,
  };
  if (currentRole === 'comercial') {
    delete payload.audio;
    payload.controls = Object.fromEntries(Object.entries(payload.controls).filter(([key]) => ['mute', 'rate', 'playback_volume', 'matrix_brightness', 'strip_brightness'].includes(key)));
  }
  return payload;
}
function administrationPayload() {
  const values = {}, reset = [];
  for (const wrapper of $('configuration-fields').querySelectorAll('[data-config-key]')) {
    const input = wrapper.querySelector('select, input');
    if (wrapper.dataset.reset === 'true') reset.push(wrapper.dataset.configKey);
    else if (wrapper.dataset.changed === 'true') {
      values[wrapper.dataset.configKey] = input.dataset.type === 'bool' ? input.value === 'true' :
        ['int', 'float'].includes(input.dataset.type) ? (input.value === '' ? null : Number(input.value)) :
        input.dataset.secret !== 'true' && !['GEMINI_FALLBACK_MODELS', 'ARBY_LOG_FILE'].includes(wrapper.dataset.configKey) && input.value === '' ? null : input.value;
    }
  }
  return {values, reset};
}
function validatePendingForms() {
  for (const [pending, id, view] of [[dirty, 'settings-form', 'audio'], [configurationDirty, 'configuration-form', 'configuration'],
      [dirty, 'ambient-content-form', 'content'],
      [contentDirty, 'content-form', 'content'], [baseContentDirty, 'base-content-form', 'content']]) {
    if (!pending) continue;
    const invalid = $(id).querySelector(':invalid');
    if (invalid) {
      location.hash = invalid.closest('[data-view]')?.dataset.view || view;
      navigate();
      if (id === 'content-form') selectContentScope('event');
      if (id === 'ambient-content-form') selectContentScope('ambient');
      if (id === 'base-content-form') {
        selectContentScope('base');
        if (invalid.id.startsWith('base-content-')) selectBaseField(invalid.id.slice('base-content-'.length));
      }
      invalid.reportValidity();
      throw new Error('Revisa el campo indicado antes de guardar. Los otros cambios se conservan.');
    }
  }
}
async function savePendingDrafts() {
  let configurationResult;
  if (dirty) {
    await api('/api/settings', 'PUT', basicSettingsPayload());
    dirty = false;
    filled = false;
    if (!configurationDirty) configurationLoaded = false;
  }
  // Explicit administrator edits take precedence over overlapping basic controls.
  if (configurationDirty) {
    configurationResult = await api('/api/admin/configuration', 'PUT', administrationPayload());
    configurationDirty = false;
    configurationLoaded = false;
    filled = false;
  }
  if (baseContentDirty) await saveBaseDraft();
  if (contentDirty) await saveContentDraft();
  return configurationResult;
}
async function runGlobalSave({apply = true, ...options} = {}) {
  if (globalSaving) return;
  if ((options.baseAction || Object.hasOwn(options, 'eventId')) && !contentLoaded) {
    throw new Error('Espera a que se cargue Contexto y frases antes de aplicar su contenido.');
  }
  validatePendingForms();
  if (apply && latest?.runtime?.fresh && (latest.runtime.visitor_busy ?? latest.runtime.busy)) {
    if (!await confirmAction('Guardar todo y aplicar', 'Se guardarán los cambios pendientes de todas las pantallas y se reiniciará Arby una sola vez. Esto interrumpirá la conversación. ¿Continuar?')) return;
  }
  validatePendingForms();
  globalSaving = true;
  pendingLabel();
  const controls = [...$('portal').querySelectorAll('input, select, textarea, button')];
  const disabled = controls.map(node => node.disabled);
  controls.forEach(node => { node.disabled = true; });
  let completed = false;
  let configurationResult;
  try {
    configurationResult = await savePendingDrafts();
    if (apply) {
      const baseAction = options.baseAction || (baseApplyPending ? 'publish' : null);
      const eventId = Object.hasOwn(options, 'eventId') ? options.eventId : eventApplyPending;
      if (baseAction) {
        baseContentData = await api('/api/content/base', 'POST', {action: baseAction});
        baseApplyPending = false;
        $('base-content-status').textContent = 'Base guardada. Se aplicará con el reinicio de Arby.';
      }
      if (eventId !== undefined) {
        contentData = await api('/api/content/activate', 'POST', {id: eventId});
        eventApplyPending = undefined;
        renderContentList();
      }
      if (options.deleteEventId) {
        contentData = await api('/api/content', 'DELETE', {id: options.deleteEventId});
        renderContent(contentData.profiles.find(profile => profile.id === contentData.active?.id) || contentData.profiles[0]);
        renderContentList();
      }
      try {
        const result = await api('/api/restart', 'POST', {target: 'arby'});
        powerMessage = result.message;
        powerUntil = Date.now() + 12000;
      } catch (error) {
        throw new Error(`Todo quedó guardado, pero no se pudo reiniciar Arby. Pulsa «Guardar todo y aplicar» para reintentar. ${error.message}`);
      }
    }
    completed = true;
  } catch (error) {
    throw new Error(`${error.message} Los cambios que aún no se guardaron siguen en sus editores.`);
  } finally {
    controls.forEach((node, index) => { node.disabled = disabled[index]; });
    globalSaving = false;
    pendingLabel();
  }
  if (completed) {
    await refresh();
    if (currentRole === 'admin' && currentView() === 'configuration' && !configurationLoaded) await loadConfiguration();
    const sync = configurationResult?.proximity_sync;
    notice(sync === 'missing_ip' ? 'Todo guardado. Falta la IP del ESP32 para enviar la distancia.' :
      sync === 'unconfirmed' ? 'Todo guardado. El ESP32 no confirmó la distancia.' :
      apply ? 'Todos los cambios guardados. Arby se está reiniciando para aplicarlos.' : 'Todos los borradores guardados. Pulsa «Guardar todo y aplicar» para activarlos.',
      ['missing_ip', 'unconfirmed'].includes(sync));
  }
  return configurationResult;
}
async function saveAndApply(options = {}) { return runGlobalSave(options); }
for (const id of ['settings-form', 'ambient-content-form']) $(id).addEventListener('submit', event => {
  event.preventDefault();
  guarded(event.submitter || $('apply'), () => saveAndApply());
});
$('apply').addEventListener('click', () => guarded($('apply'), () => saveAndApply()));

async function energyAction(target) {
  if (target === 'arby' && pendingSections().length) { await saveAndApply(); return; }
  const shutdown = target === 'shutdown';
  const title = shutdown ? 'Apagar la Raspberry' : target === 'arby' ? 'Reiniciar Arby' : 'Reiniciar la Raspberry';
  let description = shutdown ? 'Se cerrarán los servicios y el equipo se apagará. El panel dejará de responder y tendrás que encender la Raspberry físicamente para volver a usarla.' :
    target === 'arby' ? 'Se interrumpirá la conversación actual y se aplicarán los ajustes guardados. El panel permanecerá abierto.' :
    'Se interrumpirá la conversación. El panel dejará de responder mientras la Raspberry vuelve a arrancar.';
  if (dirty) description += ' Los cambios sin guardar no se aplicarán.';
  if (!await confirmAction(title, description, shutdown)) return;
  const result = await api(shutdown ? '/api/power' : '/api/restart', 'POST', {target});
  powerMessage = result.message;
  powerUntil = shutdown ? 0 : Date.now() + 12000;
  $('summary').textContent = powerMessage;
  notice(result.message);
  if (shutdown) {
    clearInterval(timer);
    $('connection').textContent = 'Apagado solicitado';
    document.querySelectorAll('main button').forEach(button => button.disabled = true);
  }
  updateTestButtons();
}
for (const [id, target] of [['restart-arby', 'arby'], ['restart-pi', 'raspberry'], ['shutdown-pi', 'shutdown']]) {
  $(id).addEventListener('click', () => guarded($(id), () => energyAction(target)));
}
$('cancel-test').addEventListener('click', () => guarded($('cancel-test'), async () => {
  await api('/api/tests/cancel', 'POST', {});
  await refresh();
}));
function connectionButton(name, subtitle, symbol, action, connected = false) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `connection-row${connected ? ' is-connected' : ''}`;
  const picture = document.createElement('span');
  picture.className = 'connection-symbol';
  picture.append(icon(symbol));
  const copy = document.createElement('span');
  copy.className = 'connection-copy';
  const title = document.createElement('strong');
  title.textContent = name;
  const status = document.createElement('span');
  status.textContent = subtitle;
  copy.append(title, status);
  const trailing = document.createElement('span');
  trailing.className = 'connection-action';
  trailing.textContent = action;
  button.append(picture, copy, trailing);
  return button;
}
function connectionGroup(container, title) {
  const heading = document.createElement('h3');
  heading.className = 'connection-group-title';
  heading.textContent = title;
  container.append(heading);
}
let wifiNetworks = [], wifiBusy = false;
function renderWifiNetworks() {
  const list = $('wifi-networks');
  list.replaceChildren();
  for (const [title, networks] of [
    ['Conectada', wifiNetworks.filter(network => network.connected)],
    ['Mis redes', wifiNetworks.filter(network => network.known && !network.connected)],
    ['Redes disponibles', wifiNetworks.filter(network => !network.known && !network.connected)],
  ]) {
    if (!networks.length) continue;
    connectionGroup(list, title);
    for (const network of networks) {
      const strength = Number(network.signal) >= 70 ? 'Señal alta' : Number(network.signal) >= 40 ? 'Señal media' : 'Señal baja';
      const secured = network.security && network.security !== '--';
      const subtitle = network.connected ? 'Conectada' : `${strength} · ${secured ? 'Con contraseña' : 'Red abierta'}`;
      const row = connectionButton(network.ssid, subtitle, 'wifi', network.connected ? '✓' : '›', network.connected);
      row.setAttribute('aria-label', `${network.ssid}, ${subtitle}`);
      row.addEventListener('click', () => {
        if (wifiBusy) return;
        $('ssid').value = network.ssid;
        $('ssid').dispatchEvent(new Event('change'));
        $('wifi-dialog-title').textContent = network.ssid;
        $('wifi-dialog').showModal();
        if (!$('wifi-credentials').hidden) $('wifi-password').focus();
      });
      list.append(row);
    }
  }
  if (!wifiNetworks.length) {
    const empty = document.createElement('p');
    empty.className = 'connection-empty';
    empty.textContent = 'No hay redes disponibles. Pulsa Buscar redes para intentar de nuevo.';
    list.append(empty);
  }
}
function updateWifiSelection() {
  const network = wifiNetworks.find(item => item.ssid === $('ssid').value);
  const secured = Boolean(network?.security && network.security !== '--');
  const needsPassword = Boolean(network && secured && !network.known);
  $('wifi-credentials').hidden = !needsPassword;
  $('wifi-password').disabled = !needsPassword;
  $('wifi-password').required = needsPassword;
  $('connect-wifi').disabled = !network || network.connected;
  $('connect-wifi').textContent = network?.connected ? 'Conectada' : 'Conectar';
  $('wifi-hint').textContent = network?.connected ? 'Esta es tu red actual.' : network?.known ? 'Se usará la contraseña guardada.' : secured ? 'Introduce la contraseña de esta red.' : 'Red abierta, sin contraseña.';
}
$('wifi-cancel').addEventListener('click', () => $('wifi-dialog').close());
$('wifi-dialog').addEventListener('close', () => {
  $('wifi-password').value = '';
  $('show-wifi-password').checked = false;
  $('wifi-password').type = 'password';
});
$('ssid').addEventListener('change', () => {
  $('wifi-password').value = '';
  $('show-wifi-password').checked = false;
  $('wifi-password').type = 'password';
  updateWifiSelection();
});
$('show-wifi-password').addEventListener('change', event => {
  $('wifi-password').type = event.target.checked ? 'text' : 'password';
});
$('refresh-network').addEventListener('click', () => guarded($('refresh-network'), async () => {
  if (wifiBusy) return;
  wifiBusy = true;
  $('network-status').textContent = 'Buscando redes Wi-Fi cercanas…';
  try {
    const result = await api('/api/network');
    const states = {full: 'Internet disponible', limited: 'Conectividad limitada', portal: 'La red puede requerir iniciar sesión', none: 'Sin conexión a internet', unknown: 'Internet sin comprobar'};
    const devices = result.devices.filter(device => device[1] !== 'loopback').map(device => `${device[0]}: ${device[3] || device[2]}`).join(' · ');
    $('network-status').textContent = states[result.connectivity] || states.unknown;
    $('network-details').textContent = `${devices}. IP: ${result.addresses.join(', ') || 'sin dirección'}`;
    const selected = $('ssid').value;
    wifiNetworks = result.networks.sort((a, b) => Number(b.connected) - Number(a.connected) || Number(b.known) - Number(a.known) || Number(b.signal) - Number(a.signal));
    const knownNetworks = result.known_networks || [];
    $('wifi-known-status').textContent = knownNetworks.length ? `${knownNetworks.length} redes guardadas · ${knownNetworks.filter(item => item.available).length} disponibles ahora.` : 'Todavía no hay redes Wi-Fi guardadas para esta conexión.';
    $('wifi-known-networks').replaceChildren();
    for (const network of knownNetworks) {
      const row = document.createElement('li');
      row.textContent = `${network.ssid} · ${network.connected ? 'Conectada' : network.available ? 'Disponible' : 'Fuera de alcance'}`;
      $('wifi-known-networks').append(row);
    }
    $('ssid').replaceChildren(new Option(wifiNetworks.length ? 'Selecciona una red disponible' : 'No se encontraron redes', ''));
    for (const network of wifiNetworks) $('ssid').append(new Option(network.ssid, network.ssid));
    renderWifiNetworks();
    $('ssid').value = wifiNetworks.some(item => item.ssid === selected) ? selected : wifiNetworks.find(item => item.connected)?.ssid || '';
    $('wifi-password').value = '';
    $('show-wifi-password').checked = false;
    $('wifi-password').type = 'password';
    $('ssid').disabled = !wifiNetworks.length;
    updateWifiSelection();
    if (!wifiNetworks.length) $('wifi-hint').textContent = 'Acerca Arby al router y pulsa Buscar redes para intentarlo de nuevo.';
    networkLoaded = true;
  } catch (error) {
    $('network-status').textContent = `No se pudieron buscar las redes: ${error.message}`;
    throw error;
  } finally { wifiBusy = false; }
}));
$('wifi-form').addEventListener('submit', event => {
  event.preventDefault();
  return guarded(event.submitter, async () => {
    if (wifiBusy) return;
    if (!await confirmAction('Cambiar de Wi-Fi', 'El portal puede desconectarse unos instantes al cambiar de red. ¿Continuar?')) return;
    const network = wifiNetworks.find(item => item.ssid === $('ssid').value);
    if (!network) throw new Error('Selecciona una red disponible.');
    const password = $('wifi-password').disabled ? '' : $('wifi-password').value;
    wifiBusy = true;
    $('network-status').textContent = `Conectando a ${network.ssid}…`;
    $('wifi-password').value = '';
    try {
      const result = await api('/api/network/connect', 'POST', {ssid: network.ssid, password, use_saved: Boolean(network.known)});
      $('network-status').textContent = result.message;
      notice(result.message);
      wifiNetworks.forEach(item => { item.connected = item.ssid === network.ssid; });
      network.known = true;
      renderWifiNetworks();
      $('wifi-dialog').close();
      networkLoaded = false;
    } catch (error) {
      $('network-status').textContent = `No se pudo conectar: ${error.message}`;
      throw error;
    } finally { wifiBusy = false; }
  });
});

let bluetoothBusy = false;
function identifiableBluetoothDevice(device) {
  const name = (device.name || '').trim();
  return Boolean(name && name !== 'Dispositivo sin nombre'
    && !/^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i.test(name));
}

async function loadBluetooth(scan = false) {
  if (bluetoothBusy) return;
  bluetoothBusy = true;
  $('refresh-bluetooth').disabled = $('scan-bluetooth').disabled = true;
  $('bluetooth-devices').setAttribute('aria-busy', 'true');
  $('bluetooth-status').textContent = scan ? 'Buscando dispositivos… Puede tardar 25 segundos.' : 'Actualizando…';
  try {
    const result = await api(scan ? '/api/bluetooth/scan' : '/api/bluetooth', scan ? 'POST' : 'GET');
    const devices = result.devices.filter(device => identifiableBluetoothDevice(device) || device.connected);
    const hiddenCount = result.devices.length - devices.length;
    $('bluetooth-status').textContent = result.powered ? 'Encendido' : 'Apagado · Pulsa Buscar para activar';
    $('bluetooth-hidden').hidden = !hiddenCount;
    $('bluetooth-hidden').textContent = hiddenCount ? `${hiddenCount} dispositivos sin nombre ocultos. Si falta el tuyo, activa su modo de emparejamiento.` : '';
    const list = $('bluetooth-devices');
    list.replaceChildren();
    let group;
    for (const device of devices.sort((a, b) => Number(b.connected) - Number(a.connected) || Number(b.paired) - Number(a.paired) || (a.name || '').localeCompare(b.name || ''))) {
      const displayName = identifiableBluetoothDevice(device) ? device.name : 'Dispositivo sin nombre';
      const title = device.connected || device.paired ? 'Mis dispositivos' : 'Otros dispositivos';
      if (title !== group) { connectionGroup(list, title); group = title; }
      const card = document.createElement('div');
      card.className = 'connection-device';
      const state = device.connected ? 'Conectado' : device.paired ? 'Guardado' : 'Disponible';
      const action = device.connected ? 'Desconectar' : 'Conectar';
      const button = connectionButton(displayName, state, 'bluetooth', action, device.connected);
      const details = document.createElement('details');
      details.className = 'connection-device-details';
      const summary = document.createElement('summary');
      summary.textContent = 'Detalles';
      const address = document.createElement('p');
      address.textContent = device.address;
      details.append(summary, address);
      button.setAttribute('aria-label', `${action} ${displayName}`);
      button.addEventListener('click', () => guarded(button, async () => {
        if (bluetoothBusy) return;
        bluetoothBusy = true;
        button.textContent = device.connected ? 'Desconectando…' : 'Conectando…';
        $('bluetooth-status').textContent = `${device.connected ? 'Desconectando' : 'Conectando'} ${displayName}…`;
        $('refresh-bluetooth').disabled = $('scan-bluetooth').disabled = true;
        $('bluetooth-devices').querySelectorAll('button').forEach(item => item.disabled = true);
        let actionError = '';
        try {
          const response = await api(`/api/bluetooth/${device.connected ? 'disconnect' : 'connect'}`, 'POST', {address: device.address});
          notice(response.message);
          audioInventory = null;
        } catch (error) {
          actionError = error.message;
          throw error;
        } finally {
          bluetoothBusy = false;
          try {
            await loadBluetooth();
          } finally {
            if (actionError) $('bluetooth-status').textContent = actionError;
          }
        }
      }));
      card.append(button, details);
      $('bluetooth-devices').append(card);
    }
    if (!devices.length) {
      const empty = document.createElement('p');
      empty.className = 'connection-empty';
      empty.textContent = 'Pon el dispositivo en modo de emparejamiento y pulsa Buscar.';
      list.append(empty);
    }
  } catch (error) {
    $('bluetooth-status').textContent = error.message;
    throw error;
  } finally {
    bluetoothBusy = false;
    $('bluetooth-devices').setAttribute('aria-busy', 'false');
    $('bluetooth-devices').querySelectorAll('button').forEach(button => { button.disabled = globalSaving; });
    $('refresh-bluetooth').disabled = $('scan-bluetooth').disabled = false;
  }
}
for (const [id, scan] of [['refresh-bluetooth', false], ['scan-bluetooth', true]]) {
  $(id).addEventListener('click', () => guarded($(id), () => loadBluetooth(scan)));
}

(async () => {
  try {
    const result = await api('/api/session');
    csrf = result.csrf;
    result.authenticated ? await showPortal() : showLogin();
  } catch (error) { showLogin(); notice('No se pudo abrir el portal. Recarga la página.', true); }
})();


let debugPaused = false, debugEvents = [];
function debugNode(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}
function renderDebug(runtime) {
  const debug = runtime.debug;
  const stale = !runtime.fresh;
  const slow = Object.values(debug?.stages || {}).some(stage => stage.slow);
  $('debug-health').textContent = !debug ? 'Sin telemetría de depuración. Activa ARBY_SUPPORT y reinicia Arby.' :
    stale ? `Sin actualizaciones: posible detención o bloqueo. Último dato: ${new Date(runtime.updated_at * 1000).toLocaleString()}.` :
    runtime.state !== 'ready' ? `Estado del proceso: ${runtime.state}` :
    slow ? 'Operación prolongada: revisa la etapa y el hilo correspondiente.' :
    runtime.busy ? 'Arby está ejecutando una solicitud.' : 'Arby está esperando actividad.';
  const stages = $('debug-stages'); stages.replaceChildren();
  for (const [source, stage] of Object.entries(debug?.stages || {})) {
    const card = debugNode('article', '', 'debug-stage');
    card.append(debugNode('strong', `${source}: ${stage.name}`),
      debugNode('p', `${stage.elapsed} s${stage.slow ? ' · operación prolongada' : ''}${stale ? ' · último dato recibido' : ''}`),
      debugNode('code', stage.location));
    stages.append(card);
  }
  const flow = $('debug-flow'); flow.replaceChildren();
  const phase = runtime.phase || 'idle';
  for (const [key, title] of [['input', 'Sensores / voz / consola'], ['queue', 'Cola'], ['loading', 'Modelo'], ['speaking', 'Voz + ojos + luces'], ['idle', 'Espera']]) {
    const active = !stale && runtime.state === 'ready' && (key === phase || key === 'queue' && runtime.busy || key === 'input' && runtime.microphone_activity);
    flow.append(debugNode('span', title, active ? 'debug-step active' : 'debug-step'));
  }
  $('debug-inputs').textContent = `Pendientes: ${runtime.debug?.pending ?? '—'} · Captura de voz: ${runtime.capture_blocked ? 'pausada por una solicitud o reproducción' : 'sin pausa del runtime'} · Actividad de micrófono: ${runtime.microphone_activity ? 'sí' : 'no'} · Nivel: ${Number(runtime.microphone_level || 0).toFixed(4)} · Último toque: ${runtime.last_touch ? `${runtime.last_touch.zone}, canal ${runtime.last_touch.channel}, ${new Date(runtime.last_touch.at * 1000).toLocaleTimeString()}` : 'ninguno registrado'}${stale ? ' · Datos sin actualizar' : ''}`;
  const threads = $('debug-threads'); threads.replaceChildren();
  for (const thread of debug?.threads || []) {
    threads.append(debugNode('h3', thread.name), debugNode('pre', thread.stack.join('\n')));
  }
  if (!debugPaused) debugEvents = debug?.events || [];
  renderDebugEvents();
}
function renderDebugEvents() {
  const query = $('debug-filter').value.toLocaleLowerCase();
  const list = $('debug-events'); list.replaceChildren();
  for (const event of [...debugEvents].reverse()) {
    const detail = JSON.stringify(event.details);
    const text = `${new Date(event.at * 1000).toLocaleTimeString()} · ${event.level} · ${event.source} · ${event.message} · ${detail}`;
    if (!text.toLocaleLowerCase().includes(query)) continue;
    list.append(debugNode('pre', text, event.level === 'error' ? 'debug-error' : ''));
  }
  if (!list.children.length) list.append(debugNode('p', 'Sin eventos para mostrar.'));
}
$('debug-filter').addEventListener('input', renderDebugEvents);
$('debug-pause').addEventListener('click', () => {
  debugPaused = !debugPaused;
  $('debug-pause').textContent = debugPaused ? 'Reanudar registro' : 'Pausar registro';
  if (latest) renderDebug(latest.runtime);
});


function showConfigurationHelp(field, row, input) {
  $('configuration-help-title').textContent = field.label;
  $('configuration-help-variable').textContent = field.variable;
  $('configuration-help-description').textContent = field.description;
  const details = [];
  if (field.unit) details.push(`Unidad: ${field.unit}`);
  if (field.min != null) details.push(`Mínimo: ${field.min}`);
  if (field.max != null) details.push(`Máximo: ${field.max}`);
  if (!field.secret) {
    const value = field.default == null || field.default === '' ? 'Automático' :
      (field.choice_labels[String(field.default)] || String(field.default));
    details.push(`Predeterminado: ${value}`);
  }
  details.push(field.source === 'portal' ? 'Origen: guardado en el portal' : 'Origen: valor predeterminado');
  $('configuration-help-details').textContent = details.join(' · ');
  const reset = $('configuration-help-reset');
  const updateReset = () => {
    reset.textContent = row.dataset.reset === 'true' ? 'Conservar valor anterior' :
      field.secret ? 'Borrar clave guardada' : 'Restablecer valor predeterminado';
  };
  updateReset();
  reset.onclick = () => {
    row.dataset.reset = String(row.dataset.reset !== 'true');
    input.disabled = row.dataset.reset === 'true';
    row.classList.toggle('configuration-reset', input.disabled);
    configurationDirty = true;
    pendingLabel();
    updateReset();
    $('configuration-help-dialog').close();
  };
  $('configuration-help-dialog').showModal();
}

async function loadConfiguration() {
  const data = await api('/api/admin/configuration');
  const container = $('configuration-fields');
  container.replaceChildren();
  $('configuration-environment').textContent = '';
  const groups = new Map();
  for (const category of data.categories) {
    const section = document.createElement('section');
    section.className = 'configuration-category';
    const title = document.createElement('h3');
    title.textContent = `# ${category.label}`;
    section.append(title);
    container.append(section);
    groups.set(category.id, section);
  }
  for (const field of data.fields) {
    const row = document.createElement('div');
    row.className = 'configuration-row';
    row.dataset.configKey = field.key;
    const label = document.createElement('label');
    label.className = 'configuration-key';
    label.textContent = ['proximity_distance_cm', 'proximity_esp32_ip'].includes(field.key) ? field.label : field.variable;
    const input = document.createElement(field.choices || field.type === 'bool' ? 'select' : 'input');
    input.id = `config-${field.key}`;
    label.htmlFor = input.id;
    if (field.choices) {
      for (const value of field.choices) input.append(new Option(value, value));
    } else if (field.type === 'bool') {
      input.append(new Option('false', 'false'), new Option('true', 'true'));
    } else {
      input.type = field.secret ? 'password' : ['int', 'float'].includes(field.type) ? 'number' : 'text';
      if (input.type === 'number') input.step = field.type === 'int' ? '1' : 'any';
      if (field.key === 'proximity_distance_cm') input.step = '0.1';
      if (field.min != null) input.min = field.min;
      if (field.max != null) input.max = field.max;
      input.autocomplete = 'off';
      input.maxLength = field.secret ? 4096 : 1024;
      input.placeholder = 'Predeterminado';
    }
    input.value = field.secret ? '' : field.value ?? '';
    input.dataset.type = field.type;
    input.dataset.secret = String(field.secret);
    if (field.secret) input.placeholder = field.configured ? 'Configurada (sin cambios)' : 'Sin clave';
    if (input.tagName === 'SELECT' && input.value === '' && field.value != null) {
      input.append(new Option(`Revisar: ${field.value}`, String(field.value), true, true));
    }
    input.addEventListener('input', () => {
      row.dataset.changed = 'true';
      row.classList.add('configuration-changed');
      configurationDirty = true;
    pendingLabel();
    });
    const equals = document.createElement('span');
    equals.className = 'configuration-equals';
    equals.textContent = '=';
    equals.setAttribute('aria-hidden', 'true');
    const help = document.createElement('button');
    help.type = 'button';
    help.className = 'configuration-help-button secondary';
    help.textContent = '?';
    help.title = `Consultar ${field.variable}`;
    help.setAttribute('aria-label', `Qué hace ${field.variable}`);
    help.setAttribute('aria-haspopup', 'dialog');
    help.addEventListener('click', () => showConfigurationHelp(field, row, input));
    row.append(label, equals, input, help);
    groups.get(field.category).append(row);
  }
  configurationLoaded = true;
  configurationDirty = false;
}
$('configuration-reload').addEventListener('click', () => guarded($('configuration-reload'), loadConfiguration));
$('configuration-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded(event.submitter, () => saveAndApply());
});

async function loadUsers() {
  const data = await api('/api/admin/users');
  portalUsers = data.users;
  $('users-list').replaceChildren();
  for (const user of portalUsers) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'secondary';
    button.textContent = `${user.username} · ${user.role}${user.active ? '' : ' · Inactivo'}`;
    button.setAttribute('aria-haspopup', 'dialog');
    button.addEventListener('click', () => openUserDialog(user));
    $('users-list').append(button);
  }
}
function openUserDialog(user = null) {
  $('users-form').reset();
  $('users-error').hidden = true;
  $('users-dialog-title').textContent = user ? 'Editar usuario' : 'Nuevo usuario';
  $('users-dialog-help').textContent = user ? 'Deja la clave vacía para conservarla.' : 'Asigna un perfil y una clave a la nueva cuenta.';
  $('account-username').value = user?.username ?? '';
  $('account-username').readOnly = Boolean(user);
  $('account-role').value = user?.role ?? 'comercial';
  $('account-active').checked = user?.active ?? true;
  $('account-password').required = !user;
  $('users-dialog').showModal();
}
$('new-user').addEventListener('click', () => openUserDialog());
$('users-cancel').addEventListener('click', () => $('users-dialog').close());
$('users-dialog').addEventListener('close', () => {
  $('account-password').value = '';
});
$('users-form').addEventListener('submit', async event => {
  event.preventDefault();
  const username = $('account-username').value;
  const submit = event.submitter;
  submit.disabled = true;
  $('users-error').hidden = true;
  try {
    await api('/api/admin/users', $('account-username').readOnly ? 'PUT' : 'POST', {
      username, role: $('account-role').value, password: $('account-password').value,
      active: $('account-active').checked,
    });
    $('users-dialog').close();
    await loadUsers();
    notice('Usuario guardado.');
  } catch (error) {
    if ($('users-dialog').open) {
      $('users-error').textContent = error.message;
      $('users-error').hidden = false;
    } else notice(error.message, true);
  } finally { submit.disabled = false; }
});

let contentLoaded = false, contentDirty = false, contentData = null, contentId = null;
let baseContentData = null, baseContentDirty = false;
let selectedBaseField = 'knowledge';
function selectContentScope(scope) {
  for (const name of ['base', 'event', 'ambient']) {
    $(`content-${name}-panel`).hidden = name !== scope;
    $(`content-scope-${name}`).setAttribute('aria-pressed', String(name === scope));
  }
}
$('content-scope-base').addEventListener('click', () => selectContentScope('base'));
$('content-scope-event').addEventListener('click', () => selectContentScope('event'));
$('content-scope-ambient').addEventListener('click', () => selectContentScope('ambient'));
$('content-frequency').addEventListener('click', () => selectContentScope('ambient'));
function selectBaseField(key) {
  selectedBaseField = key;
  document.querySelectorAll('[data-base-field]').forEach(node => {
    node.hidden = node.dataset.baseField !== key;
  });
  $('base-content-nav').querySelectorAll('button').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.field === key));
  });
  $('base-content-upload-target').value = key;
}
$('base-content-upload-target').addEventListener('change', event => selectBaseField(event.target.value));

function renderContent(profile) {
  $('content-form').hidden = !profile;
  $('content-empty').hidden = Boolean(profile);
  $('schedule-create').disabled = !profile;
  $('schedule-event-name').textContent = profile ? `Evento: ${profile.name || 'Nuevo evento'}` : 'Crea un perfil para programarlo.';
  if (!profile) { contentId = null; contentDirty = false; return; }
  $('content-profile').disabled = false;
  contentId = profile.id;
  for (const key of ['name', 'instructions', 'context']) $(`content-${key}`).value = profile[key];
  for (const key of ['greetings', 'phrases']) $(`content-${key}`).value = profile[key].join('\n');
  contentDirty = false;
  $('content-status').textContent = 'Borrador del evento.';
}
function renderContentList() {
  const select = $('content-profile');
  select.replaceChildren(...contentData.profiles.map(profile => new Option(profile.name, profile.id)));
  select.value = contentId;
  select.disabled = !contentData.profiles.length;
  $('content-delete').disabled = !contentId;
  $('content-delete').hidden = !contentId;
  renderContentActive();
}
function renderContentActive() {
  const selected = contentData?.active?.name || 'Base compartida';
  const runtime = latest?.runtime;
  const applied = runtime?.effective?.event_profile?.name || 'Base compartida';
  $('content-active').textContent = !runtime?.fresh ? `Seleccionado: ${selected} · Sin confirmar` :
    runtime.pending_changes ? `En uso: ${applied} · Por aplicar: ${selected}` :
    `En uso: ${applied}`;
}
async function loadContent() {
  const [data, base] = await Promise.all([api('/api/content'), api('/api/content/base')]);
  renderBaseContent(base);
  contentData = data;
  const profile = data.profiles.find(item => item.id === data.active?.id) || data.profiles[0];
  renderContent(profile);
  renderContentList();
  contentLoaded = true;
  await loadSchedules();
}
$('content-profile').addEventListener('change', event => {
  if (contentDirty) {
    event.target.value = contentId;
    notice('Guarda el borrador antes de cambiar de evento.', true);
    return;
  }
  renderContent(contentData.profiles.find(profile => profile.id === event.target.value));
});
$('content-delete').addEventListener('click', () => guarded($('content-delete'), async () => {
  if (!contentLoaded || !contentId || globalSaving) return;
  const id = contentId;
  const saved = contentData.profiles.find(profile => profile.id === id);
  const active = contentData.active?.id === id;
  const name = saved?.name || $('content-name').value || 'este borrador';
  const message = active ? `Se eliminará «${name}» y Arby volverá a la base compartida. Se guardarán los otros cambios pendientes y se reiniciará Arby.` :
    `Se eliminará «${name}» con su contexto y frases.${contentDirty ? ' Los cambios de este borrador también se descartarán.' : ''}`;
  if (!await confirmAction('Eliminar evento', message, true)) return;
  const wasDirty = contentDirty;
  const pendingEvent = eventApplyPending;
  contentDirty = false;
  if (eventApplyPending === id) eventApplyPending = undefined;
  try {
    if (active) {
      await saveAndApply({eventId: null, deleteEventId: id});
      if (contentData.profiles.some(profile => profile.id === id)) { contentDirty = wasDirty; eventApplyPending = pendingEvent; return; }
    } else {
      if (saved) contentData = await api('/api/content', 'DELETE', {id});
      renderContent(contentData.profiles.find(profile => profile.id === contentData.active?.id) || contentData.profiles[0]);
      renderContentList();
      notice('Evento eliminado.');
    }
  } catch (error) {
    if (contentData.profiles.some(profile => profile.id === id)) { contentDirty = wasDirty; eventApplyPending = pendingEvent; }
    throw error;
  } finally { pendingLabel(); }
}));
$('content-new').addEventListener('click', () => {
  if (!contentLoaded) return;
  if (contentDirty) { notice('Guarda el borrador antes de crear otro evento.', true); return; }
  renderContent({id: `event-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`, name: '', instructions: '', context: '', greetings: ['¡Hola! Soy Arby. ¡Qué gusto recibirte!'], phrases: []});
  $('content-profile').add(new Option('Nuevo evento', contentId));
  $('content-profile').value = contentId;
  contentDirty = true;
  pendingLabel();
  $('content-name').focus();
});
$('content-form').addEventListener('input', () => {
  contentDirty = true;
  pendingLabel();
  $('content-status').textContent = 'Hay cambios sin guardar en este borrador.';
});
$('content-file').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (!/\.(txt|md)$/i.test(file.name) || file.size > 96000) throw new Error('Selecciona un archivo .txt o .md de hasta 96 KB.');
    const text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
    if (text.includes('\0')) throw new Error('El archivo debe contener texto UTF-8.');
    const combined = [$('content-context').value.trim(), text.trim()].filter(Boolean).join('\n\n');
    if (combined.length > 24000) throw new Error('El contexto combinado supera los 24 000 caracteres. Resume o divide el documento.');
    $('content-context').value = combined;
    contentDirty = true;
  pendingLabel();
    $('content-status').textContent = `Se añadió ${file.name}. Revisa el texto y guarda el borrador.`;
  } catch (error) { notice(error.message, true); }
  finally { event.target.value = ''; }
});
async function saveContentDraft() {
  if (!$('content-form').reportValidity()) throw new Error('Completa el nombre, el contexto y al menos un saludo.');
  const profile = {id: contentId};
  for (const key of ['name', 'instructions', 'context']) profile[key] = $(`content-${key}`).value.trim();
  for (const key of ['greetings', 'phrases']) profile[key] = $(`content-${key}`).value.split('\n').map(line => line.trim()).filter(Boolean);
  contentData = await api('/api/content', 'PUT', profile);
  contentDirty = false;
  eventApplyPending = contentId;
  renderContentList();
  $('content-status').textContent = 'Borrador guardado. Pendiente de aplicar.';
}
$('content-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded($('content-save'), () => runGlobalSave({apply: false}));
});
$('content-activate').addEventListener('click', () => guarded($('content-activate'), () => saveAndApply({eventId: contentId})));
$('content-default').addEventListener('click', () => guarded($('content-default'), () => saveAndApply({eventId: null})));

function renderBaseContent(data) {
  baseContentData = data;
  $('base-content-fields').replaceChildren();
  $('base-content-upload-target').replaceChildren();
  $('base-content-nav').replaceChildren();
  const guidance = {
    knowledge: ['Conocimiento', 'Información que Arby consulta para responder. Conserva los encabezados de Bloque A y Bloque B.'],
    style: ['Identidad y comportamiento', 'Identidad y comportamiento en modo oficina.'],
    conversation_style: ['Forma de conversar', 'Tono, longitud y estilo de las respuestas en modo oficina.'],
    office_phrases: ['Frases de oficina', 'Frases cuando está libre en modo oficina. Una por línea: hasta 50 frases de 500 caracteres cada una. Vacío desactiva estas frases. Guarda y aplica para usarlas. Ajusta la frecuencia y «Hablar de vez en cuando» en la opción «Modo y frases automáticas».'],
    clarification: ['Cuando no entiende', 'Cómo pedir una aclaración.'],
    profile_event_style: ['Reglas de los eventos', 'Se aplica a todos los perfiles de evento.'],
    event_style: ['Evento sin perfil', 'Comportamiento en modo evento cuando no has activado un perfil.'],
    venue: ['Lugar y organización', 'Información del lugar utilizada en modo evento cuando no hay un perfil activo.'],
    menu: ['Carta y productos', 'Productos y servicios utilizados en modo evento cuando no hay un perfil activo.'],
  };
  const fields = [...data.fields].sort((a, b) => Object.keys(guidance).indexOf(a.key) - Object.keys(guidance).indexOf(b.key));
  for (const field of fields) {
    const [title, description] = guidance[field.key] || [field.label, ''];
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = title;
    button.dataset.field = field.key;
    button.setAttribute('aria-controls', `base-editor-${field.key}`);
    button.addEventListener('click', () => selectBaseField(field.key));
    $('base-content-nav').append(button);
    const details = document.createElement('div');
    details.id = `base-editor-${field.key}`;
    details.dataset.baseField = field.key;
    details.className = 'base-content-field';
    const summary = document.createElement('h3');
    summary.textContent = title;
    const hint = document.createElement('p');
    hint.className = 'hint';
    hint.textContent = description;
    const label = document.createElement('label');
    label.htmlFor = `base-content-${field.key}`;
    label.textContent = 'Contenido del borrador';
    const input = document.createElement('textarea');
    input.id = label.htmlFor;
    input.rows = 16;
    input.maxLength = field.limit;
    input.value = data.draft[field.key];
    const count = document.createElement('p');
    count.className = 'hint content-character-count';
    const updateCount = () => { count.textContent = `${input.value.length.toLocaleString('es-CO')} / ${field.limit.toLocaleString('es-CO')} caracteres`; };
    input.addEventListener('input', updateCount);
    updateCount();
    details.append(summary, hint, label, input, count);
    $('base-content-fields').append(details);
    $('base-content-upload-target').add(new Option(field.label, field.key));
  }
  selectBaseField(data.fields.some(field => field.key === selectedBaseField) ? selectedBaseField : data.fields[0].key);
  baseContentDirty = false;
  $('base-content-status').textContent = data.published
    ? 'Base personalizada. Estás editando su borrador.'
    : 'Base original. Puedes editarla aquí.';
}
$('base-content-form').addEventListener('input', () => {
  baseContentDirty = true;
  pendingLabel();
  $('base-content-status').textContent = 'Hay cambios sin guardar en la base.';
});
async function saveBaseDraft() {
  const draft = Object.fromEntries(baseContentData.fields.map(field => [field.key, $(`base-content-${field.key}`).value]));
  baseContentData = await api('/api/content/base', 'PUT', draft);
  baseContentDirty = false;
  baseApplyPending = true;
  $('base-content-status').textContent = 'Borrador guardado. Pendiente de aplicar.';
}
$('base-content-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded($('base-content-save'), () => runGlobalSave({apply: false}));
});
$('base-content-publish').addEventListener('click', () => guarded($('base-content-publish'), () => saveAndApply({baseAction: 'publish'})));
$('base-content-restore').addEventListener('click', () => guarded($('base-content-restore'), () => saveAndApply({baseAction: 'restore'})));
$('base-content-file').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file || !baseContentData) return;
  const field = baseContentData.fields.find(item => item.key === $('base-content-upload-target').value);
  try {
    if (!/\.(txt|md)$/i.test(file.name) || file.size > field.limit * 4) throw new Error('Selecciona un archivo .txt o .md dentro del límite del apartado.');
    const text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
    if (text.includes('\0')) throw new Error('El archivo debe contener texto UTF-8.');
    if (globalSaving) throw new Error('Espera a que termine la operación actual y vuelve a añadir el archivo.');
    const input = $(`base-content-${field.key}`);
    const combined = [input.value.trim(), text.trim()].filter(Boolean).join('\n\n');
    if (combined.length > field.limit) throw new Error(`El apartado admite hasta ${field.limit} caracteres.`);
    input.value = combined;
    selectBaseField(field.key);
    input.dispatchEvent(new Event('input', {bubbles: true}));
    baseContentDirty = true;
  pendingLabel();
    $('base-content-status').textContent = `Se añadió ${file.name}. Revisa y guarda el borrador base.`;
  } catch (error) { notice(error.message, true); }
  finally { event.target.value = ''; }
});

let schedulesChecked = 0;
function renderSchedules(schedules) {
  $('event-schedules').replaceChildren();
  const states = {pending: 'Programado', starting: 'Aplicando', running: 'Activo', ending: 'Finalizando',
    completed: 'Finalizado', missed: 'Horario no ejecutado', cancelled: 'Cancelado'};
  const format = value => new Date(value).toLocaleString('es-CO', {timeZone: 'America/Bogota', dateStyle: 'medium', timeStyle: 'short'});
  for (const schedule of schedules) {
    const row = document.createElement('article');
    row.className = 'panel schedule-row';
    const copy = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = schedule.name;
    const dates = document.createElement('p');
    dates.className = 'hint';
    dates.textContent = `Inicio: ${format(schedule.starts_at)}`;
    const status = document.createElement('p');
    status.className = 'hint';
    status.textContent = schedule.error || states[schedule.state] || schedule.state;
    copy.append(title, dates, status);
    row.append(copy);
    if (['pending', 'starting', 'running', 'ending'].includes(schedule.state)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = schedule.state === 'pending' ? 'Cancelar inicio' : 'Cerrar evento';
      button.addEventListener('click', () => guarded(button, async () => {
        if (!await confirmAction(schedule.state === 'pending' ? 'Cancelar inicio' : 'Cerrar evento', schedule.state === 'pending' ? `¿Cancelar el inicio de «${schedule.name}»?` : `¿Cerrar «${schedule.name}»? Arby volverá a la base compartida en modo oficina.`)) return;
        const data = await api('/api/content/schedules', 'DELETE', {id: schedule.id});
        renderSchedules(data.schedules);
        $('schedule-status').textContent = schedule.state === 'pending' ? 'Programación cancelada.' : 'Cierre solicitado. Se aplicará en unos segundos.';
      }));
      row.append(button);
    }
    $('event-schedules').append(row);
  }
}
async function loadSchedules() {
  const data = await api('/api/content/schedules');
  schedulesChecked = Date.now();
  renderSchedules(data.schedules);
}
$('schedule-form').addEventListener('submit', event => {
  event.preventDefault();
  guarded($('schedule-create'), async () => {
    if (!contentId || !contentLoaded) throw new Error('Selecciona un perfil de evento.');
    if (contentDirty) {
      if (!$('content-form').reportValidity()) return;
      const previousPending = eventApplyPending;
      await saveContentDraft();
      eventApplyPending = previousPending;
      pendingLabel();
    }
    const data = await api('/api/content/schedules', 'POST', {
      event_id: contentId, start: $('schedule-start').value,
    });
    renderSchedules(data.schedules);
    $('schedule-status').textContent = 'Evento programado · Hora de Bogotá. El portal debe permanecer encendido.';
  });
});
