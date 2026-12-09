const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../static/portal.js'), 'utf8');
function harness() {
  const nodes = new Map(), calls = [], errors = [];
  function makeNode(tag = 'div') {
    return {tag, children: [], listeners: {}, attributes: {}, value: '', disabled: false, hidden: false,
      set textContent(text) {this.text = text; this.children = [];},
      get textContent() {return this.text || this.children.map(node => node.textContent || '').join(' ');},
      append(...nodes) {this.children.push(...nodes);}, replaceChildren(...nodes) {this.text = ''; this.children = nodes;},
      setAttribute(key, value) {this.attributes[key] = value;},
      addEventListener(type, fn) {this.listeners[type] = fn;}, dispatchEvent(event) {return this.listeners[event.type]?.(event);},
      showModal() {this.open = true;}, close() {this.open = false; this.listeners.close?.();}, focus() {},
      querySelectorAll(tag) {return this.children.flatMap(node => [...(node.tag === tag ? [node] : []), ...(node.querySelectorAll?.(tag) || [])]);}};
  }
  const $ = id => {if (!nodes.has(id)) nodes.set(id, makeNode()); return nodes.get(id);};
  const state = {fail: null,
    wifi: {connectivity: 'full', devices: [['wlan0', 'wifi', 'connected', 'Home']], addresses: ['192.0.2.1'], known_networks: [], networks: [
      {ssid: 'New', security: 'WPA2', signal: 90}, {ssid: 'Home', connected: true, known: true, security: 'WPA2', signal: 70},
      {ssid: 'Saved', known: true, security: 'WPA2', signal: 50}, {ssid: 'Open', security: '--', signal: 30}]},
    bluetooth: {powered: true, devices: [{name: 'F68', address: 'AA:BB:CC:DD:EE:FF', connected: true, paired: true},
      {name: 'Headset', address: '11:22:33:44:55:66'}, {name: '22:33:44:55:66:77', address: '22:33:44:55:66:77'}]}};
  const context = vm.createContext({$, document: {createElement: makeNode}, icon: () => makeNode('svg'),
    Event: function(type) {this.type = type;}, Option: function(name, value) {this.tag = 'option'; this.textContent = name; this.value = value;},
    networkLoaded: false, globalSaving: false, audioInventory: {}, notice() {}, confirmAction: async () => true,
    guarded: async (button, fn) => {button.disabled = true; try {return await fn();} catch (e) {errors.push(e.message);} finally {button.disabled = false;}},
    api: async (url, method, payload) => {
      calls.push({url, method, payload});
      if (state.fail === url) {state.fail = null; throw new Error('Fallo de conexión');}
      if (url === '/api/network') return state.wifi;
      if (url === '/api/bluetooth' || url === '/api/bluetooth/scan') return state.bluetooth;
      return {message: 'Conectado'};
    }});
  const start = source.indexOf('function connectionButton(');
  vm.runInContext(source.slice(start, source.indexOf('\n(async () => {', start)) + '\nglobalThis.loadBluetoothForTest = loadBluetooth;', context);
  const scanWifi = () => $('refresh-network').listeners.click();
  const wifiRow = name => $('wifi-networks').children.find(row => row.tag === 'button' && row.children[1].children[0].textContent === name);
  const submit = () => $('wifi-form').listeners.submit({preventDefault() {}, submitter: $('connect-wifi')});
  return {$, state, calls, errors, scanWifi, wifiRow, submit, loadBluetooth: () => context.loadBluetoothForTest()};
}
test('Wi-Fi shows connected and saved networks first, with technical details collapsed', async () => {
  const h = harness(); await h.scanWifi();
  const rows = h.$('wifi-networks').children.filter(node => node.tag === 'button');
  assert.deepEqual(rows.map(row => row.children[1].children[0].textContent), ['Home', 'Saved', 'New', 'Open']);
  assert.equal(h.$('network-status').textContent, 'Internet disponible');
  assert.match(h.$('network-details').textContent, /192.0.2.1/);
  h.wifiRow('Home').listeners.click();
  assert.equal(h.$('connect-wifi').disabled, true);
});
test('new secured network asks for a password and connects to the selected SSID', async () => {
  const h = harness(); await h.scanWifi(); h.wifiRow('New').listeners.click();
  assert.equal(h.$('wifi-dialog').open, true); assert.equal(h.$('wifi-password').required, true);
  h.$('wifi-password').value = 'test-password'; await h.submit();
  const request = h.calls.find(call => call.url === '/api/network/connect');
  assert.equal(request.payload.ssid, 'New'); assert.equal(request.payload.password, 'test-password');
  assert.equal(request.payload.use_saved, false); assert.equal(h.$('wifi-dialog').open, false);
  assert.equal(h.$('wifi-password').value, '');
});
test('saved network reuses its saved credentials and open network does not ask for a password', async () => {
  const h = harness(); await h.scanWifi(); h.wifiRow('Saved').listeners.click();
  assert.equal(h.$('wifi-password').disabled, true); await h.submit();
  const request = h.calls.find(call => call.url === '/api/network/connect');
  assert.equal(request.payload.password, ''); assert.equal(request.payload.use_saved, true);
  h.wifiRow('Open').listeners.click();
  assert.equal(h.$('wifi-password').required, false); assert.equal(h.$('wifi-credentials').hidden, true);
});
test('failed Wi-Fi connection leaves the dialog open and displays the error', async () => {
  const h = harness(); await h.scanWifi(); h.wifiRow('Saved').listeners.click();
  h.state.fail = '/api/network/connect'; await h.submit();
  assert.equal(h.$('wifi-dialog').open, true); assert.match(h.$('network-status').textContent, /Fallo de conexión/);
});
test('Bluetooth shows connected devices first and keeps addresses inside details', async () => {
  const h = harness(); await h.loadBluetooth();
  const devices = h.$('bluetooth-devices').children.filter(node => node.className === 'connection-device');
  assert.equal(devices.length, 2);
  assert.match(devices[0].children[0].textContent, /F68/);
  assert.equal(devices[0].children[1].tag, 'details');
  assert.match(devices[0].children[1].textContent, /AA:BB:CC/);
  assert.equal(h.$('bluetooth-hidden').hidden, false);
  await devices[0].children[0].listeners.click();
  assert.ok(h.calls.some(call => call.url === '/api/bluetooth/disconnect'));
});
test('Bluetooth scan failure preserves the list and permits retry', async () => {
  const h = harness(); await h.loadBluetooth();
  const before = h.$('bluetooth-devices').children.length;
  h.state.fail = '/api/bluetooth'; await assert.rejects(h.loadBluetooth(), /Fallo de conexión/);
  assert.equal(h.$('bluetooth-devices').children.length, before);
  assert.equal(h.$('refresh-bluetooth').disabled, false);
  assert.equal(h.$('bluetooth-devices').attributes['aria-busy'], 'false');
});
