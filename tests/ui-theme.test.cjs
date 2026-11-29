const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../frontend/ui/shared/theme.js'), 'utf8');

function boot(stored = null, blocked = false, search = '') {
  const state = { stored, search, documentEvents: {}, windowEvents: {} };
  const root = { dataset: {} }, meta = {};
  const buttons = ['light', 'dark'].map(choice => ({
    dataset: { themeChoice: choice }, attributes: {},
    setAttribute(key, value) { this.attributes[key] = value; },
    addEventListener(type, handler) { this[type] = handler; },
  }));
  const document = {
    documentElement: root,
    querySelector: () => meta,
    querySelectorAll: () => buttons,
    addEventListener: (type, handler) => { state.documentEvents[type] = handler; },
  };
  const localStorage = {
    getItem(key) { assert.equal(key, 'secubridge-theme'); if (blocked) throw Error('blocked'); return state.stored; },
    setItem(key, value) { assert.equal(key, 'secubridge-theme'); if (blocked) throw Error('blocked'); state.stored = value; },
  };
  vm.runInNewContext(source, {
    document, localStorage,
    window: {
      location: { search, pathname: '/demo', hash: '' },
      history: { replaceState: (_state, _title, path) => { state.replacedPath = path; state.search = ''; } },
      addEventListener: (type, handler) => { state.windowEvents[type] = handler; },
    },
  });
  return { state, root, meta, buttons, ready: () => state.documentEvents.DOMContentLoaded() };
}

test('first visit and invalid preferences default to light', () => {
  for (const stored of [null, '', 'sepia', 'DARK']) assert.equal(boot(stored).root.dataset.theme, 'light');
});
test('stored dark is applied before DOMContentLoaded', () => {
  const page = boot('dark');
  assert.equal(page.root.dataset.theme, 'dark');
  assert.equal(page.meta.content, '#0c0d10');
});
test('landing entry starts dark once, then a manual light choice persists', () => {
  const page = boot('light', false, '?theme=dark');
  assert.equal(page.root.dataset.theme, 'dark');
  assert.equal(page.state.stored, 'dark');
  assert.equal(page.state.replacedPath, '/demo');
  page.ready(); page.buttons[0].click();
  assert.equal(page.state.stored, 'light');
  assert.equal(boot(page.state.stored).root.dataset.theme, 'light');
});
test('buttons expose the active preference after DOMContentLoaded', () => {
  const page = boot('dark'); page.ready();
  assert.equal(page.buttons[0].attributes['aria-pressed'], 'false');
  assert.equal(page.buttons[1].attributes['aria-pressed'], 'true');
});
test('clicks toggle, save and restore the preference on next load', () => {
  const page = boot(); page.ready(); page.buttons[1].click();
  assert.equal(page.root.dataset.theme, 'dark');
  assert.equal(page.state.stored, 'dark');
  assert.equal(page.buttons[1].attributes['aria-pressed'], 'true');
  assert.equal(boot(page.state.stored).root.dataset.theme, 'dark');
  page.buttons[0].click();
  assert.equal(page.state.stored, 'light');
  assert.equal(page.meta.content, '#f5f6f8');
  assert.equal(boot(page.state.stored).root.dataset.theme, 'light');
});
test('blocked storage does not break initialization or toggling', () => {
  const page = boot('dark', true); page.ready();
  assert.equal(page.root.dataset.theme, 'light');
  assert.doesNotThrow(() => page.buttons[1].click());
  assert.equal(page.root.dataset.theme, 'dark');
});
test('cross-tab storage events synchronize controls without rewriting storage', () => {
  const page = boot(); page.ready();
  page.state.windowEvents.storage({ key: 'secubridge-theme', newValue: 'dark' });
  assert.equal(page.root.dataset.theme, 'dark');
  assert.equal(page.buttons[1].attributes['aria-pressed'], 'true');
  assert.equal(page.state.stored, null);
  page.state.windowEvents.storage({ key: 'unrelated', newValue: 'light' });
  assert.equal(page.root.dataset.theme, 'dark');
  page.state.windowEvents.storage({ key: null, newValue: null });
  assert.equal(page.root.dataset.theme, 'light');
});
