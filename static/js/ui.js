export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}

export function button(text, type, handler, symbol) {
  const node = el('button', `button ${type}`, text);
  node.type = 'button';
  if (symbol) node.append(icon(symbol));
  node.addEventListener('click', handler);
  return node;
}

export function dateLabel(date, options) {
  return new Intl.DateTimeFormat('ru-RU', {...options, timeZone: 'UTC'}).format(new Date(date + 'T12:00:00Z'));
}

export function dateRange(start, end) {
  const sameMonth = start.slice(0, 7) === end.slice(0, 7);
  const endText = dateLabel(end, {day: 'numeric', month: 'long', year: 'numeric'}).replace(/\sг\.$/, ' года');
  if (start === end) return endText;
  const startText = dateLabel(start, sameMonth ? {day: 'numeric'} : {day: 'numeric', month: 'long', year: 'numeric'});
  return startText + '–' + endText;
}

export function detailList(items) {
  const list = el('dl', 'details');
  for (const [label, value] of items) {
    const row = el('div', 'detail-row');
    const description = el('dd');
    if (typeof value === 'string') description.textContent = value;
    else description.append(value);
    row.append(el('dt', '', label), description);
    list.append(row);
  }
  return list;
}
