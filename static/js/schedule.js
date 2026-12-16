import {dateLabel, el, icon} from './ui.js';

export function wallClock(now, timezone) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(now);
  const p = Object.fromEntries(parts.map(part => [part.type, part.value]));
  return {date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}:${p.second}`};
}

export function eventState(event, clock) {
  const {date, time} = clock;
  const dayDistance = (Date.parse(event.start) - Date.parse(date)) / 86400000;
  if (date > event.end || (date === event.end && event.end_time && time >= event.end_time + ':00')) {
    return {phase: 'ended'};
  }
  if (dayDistance >= 0 && event.start_time) {
    const target = Date.parse(`${event.start}T${event.start_time}:00Z`);
    const current = Date.parse(`${date}T${time}Z`);
    const minutes = Math.ceil((target - current) / 60000);
    if (minutes > 0) {
      const days = Math.floor(minutes / 1440);
      const hours = Math.floor(minutes % 1440 / 60);
      const rest = minutes % 60;
      const label = [days && `${days} дн.`, hours && `${hours} ч`, rest && `${rest} мин`].filter(Boolean).join(' ');
      return {phase: 'countdown', label};
    }
  }
  if (dayDistance > 0) {
    const form = new Intl.PluralRules('ru').select(dayDistance);
    return {phase: 'countdown', label: `${dayDistance} ${{one: 'день', few: 'дня', many: 'дней', other: 'дня'}[form]}`};
  }
  if (date === event.start && !event.start_time) return {phase: 'today'};
  return {phase: 'ongoing'};
}

export function milestones(days, clock) {
  const {date, time} = clock;
  const today = days.find(day => day.date === date);
  const current = today?.items.find(item => item.start_time && item.end_time
    && item.start_time + ':00' <= time && time < item.end_time + ':00');
  const upcoming = days.filter(day => day.date >= date).flatMap(day => {
    const timed = day.items.filter(item => item.start_time
      && (day.date > date || item.start_time + ':00' > time)).sort((a, b) => a.start_time.localeCompare(b.start_time));
    if (timed.length) return timed;
    const untimed = day.items.find(item => !item.start_time);
    return untimed ? [untimed] : [];
  })[0];
  return {current, upcoming};
}

export function timeLabel(item) {
  if (!item.start_time) return 'Время уточняется';
  return item.end_time ? `${item.start_time}–${item.end_time}` : item.start_time;
}

export function scheduleScreen(model, clock, selected, onSelect) {
  const frame = el('section', 'enter');
  const title = el('div', 'page-title');
  title.append(el('p', 'eyebrow', model.event.city), el('h1', '', 'Программа совещания'));
  const hint = el('p', 'muted');
  hint.append(icon('clock'), document.createTextNode(model.timezone === 'Europe/Moscow' ? 'Время московское' : model.timezone));
  title.append(hint);
  frame.append(title);
  if (!model.schedule.length) {
    frame.append(el('p', 'card empty', 'Программа уточняется.'));
    return frame;
  }

  const day = model.schedule.find(item => item.date === selected) || model.schedule[0];
  const tabs = el('div', 'date-tabs');
  tabs.setAttribute('role', 'group');
  tabs.setAttribute('aria-label', 'Дата программы');
  for (const item of model.schedule) {
    const tab = el('button', 'date-tab');
    tab.type = 'button';
    tab.dataset.date = item.date;
    tab.setAttribute('aria-pressed', String(item.date === day.date));
    tab.append(
      el('span', 'date-tab-date', dateLabel(item.date, {day: 'numeric', month: 'long'})),
      el('span', 'date-tab-day', dateLabel(item.date, {weekday: 'long'})),
    );
    tab.addEventListener('click', () => onSelect(item.date));
    tabs.append(tab);
  }
  frame.append(tabs);
  const heading = el('div', 'schedule-heading');
  heading.append(el('h2', '', day.title));
  if (day.items.some(item => item.status === 'preliminary')) {
    heading.append(el('span', 'badge', 'Предварительная программа'));
  }
  frame.append(heading);
  if (!day.items.length) {
    frame.append(el('p', 'card empty', 'Программа этого дня уточняется.'));
    return frame;
  }
  const {current, upcoming} = milestones(model.schedule, clock);
  const timeline = el('ol', 'timeline');
  for (const item of day.items) {
    const row = el('li', 'timeline-item');
    const content = el('article', 'card timeline-card');
    const active = item.id === current?.id;
    const next = item.id === upcoming?.id && item.start_time;
    if (active || next) row.classList.add(active ? 'current' : 'upcoming');
    if (item.featured) content.classList.add('featured');
    const time = el('div', 'timeline-time', timeLabel(item));
    const badges = el('div', 'item-badges');
    badges.append(el('span', 'category', item.category), el('span', 'badge', item.status === 'confirmed' ? 'Подтверждено' : 'Предварительно'));
    if (active || next) badges.prepend(el('span', 'badge highlight', active ? 'Сейчас' : 'Далее'));
    const place = el('p', 'item-place');
    place.append(icon(item.featured ? 'building' : 'pin'), document.createTextNode([item.place, item.address].filter(Boolean).join(' · ') || 'Место уточняется'));
    content.append(badges, el('h3', '', item.title), el('p', 'muted', item.description), place);
    row.append(time, content);
    timeline.append(row);
  }
  frame.append(timeline);
  return frame;
}
