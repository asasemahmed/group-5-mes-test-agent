// Lists the visible interactive elements of the page the way a person sees them:
// ARIA role, accessible name and current value (for a select also its option labels).
// Each element gets a number in the attribute data-agent-ref, which the actuator uses
// to find it again. Element ids, data-testid attributes and option values are never
// reported. Returns {title, text, truncated, elements}.
(maxTextChars) => {
  document.querySelectorAll('[data-agent-ref]').forEach((el) => el.removeAttribute('data-agent-ref'));

  const SELECTOR = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link]';

  const isVisible = (el) => {
    if (typeof el.checkVisibility === 'function'
        && !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();

  const nameOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return clean(aria);
    if (el.labels && el.labels.length) return clean(Array.from(el.labels).map((l) => l.innerText).join(' '));
    if (el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes(el.type)) return clean(el.value);
    const text = clean(el.innerText);
    if (text) return text;
    return clean(el.getAttribute('placeholder') || el.getAttribute('title'));
  };

  const roleOf = (el) => {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const type = el.type;
      if (['submit', 'button', 'reset'].includes(type)) return 'button';
      if (type === 'checkbox' || type === 'radio') return type;
      if (type === 'search') return 'searchbox';
      if (type === 'number') return 'spinbutton';
      return 'textbox';
    }
    return tag;
  };

  const elements = [];
  let n = 0;
  for (const el of document.querySelectorAll(SELECTOR)) {
    if (el.disabled || !isVisible(el)) continue;
    n += 1;
    el.setAttribute('data-agent-ref', String(n));
    const item = {ref: n, role: roleOf(el), name: nameOf(el)};
    if (el.tagName === 'SELECT') {
      item.value = el.selectedIndex >= 0 ? clean(el.options[el.selectedIndex].text) : '';
      item.options = Array.from(el.options).map((o) => clean(o.text));
    } else if ((el.tagName === 'INPUT' && !['submit', 'button', 'reset'].includes(el.type)) || el.tagName === 'TEXTAREA') {
      item.value = el.value;
    }
    elements.push(item);
  }

  let text = (document.body.innerText || '').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  const truncated = text.length > maxTextChars;
  if (truncated) text = text.slice(0, maxTextChars);
  return {title: document.title, text, truncated, elements};
}
