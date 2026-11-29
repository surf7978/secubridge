/* Apply the stored theme before styles paint; no application state is required. */
(() => {
  const key = 'secubridge-theme';
  const root = document.documentElement;
  let current = 'light';
  const normalize = value => value === 'dark' ? 'dark' : 'light';

  function apply(value, persist = false) {
    current = normalize(value);
    root.dataset.theme = current;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = current === 'dark' ? '#0c0d10' : '#f5f6f8';
    document.querySelectorAll('[data-theme-choice]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.themeChoice === current));
    });
    if (persist) {
      try { localStorage.setItem(key, current); } catch { /* Page-local use still works. */ }
    }
  }

  try { current = normalize(localStorage.getItem(key)); } catch { /* Default to light. */ }
  if (window.location?.search === '?theme=dark') {
    current = 'dark';
    try { localStorage.setItem(key, current); } catch { /* Page-local use still works. */ }
    try { window.history?.replaceState(null, '', window.location.pathname + window.location.hash); }
    catch { /* The selected theme still applies to this page. */ }
  }
  apply(current);
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-theme-choice]').forEach(button => {
      button.addEventListener('click', () => apply(button.dataset.themeChoice, true));
    });
    apply(current);
  }, { once: true });
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) apply(event.newValue);
  });
})();
