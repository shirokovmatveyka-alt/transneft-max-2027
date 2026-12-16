import {connect, request} from './api.js';
import {registration} from './registration.js';
import {eventState, milestones, scheduleScreen, timeLabel, wallClock} from './schedule.js';
import {button, dateLabel, dateRange, detailList, el, icon} from './ui.js';

const byId = id => document.getElementById(id);
const main = byId('main');
const nav = byId('nav');
const header = byId('header');
const profileButton = byId('header-profile');
let model;
let screen;
let demo;
let selectedDay;
let clockOffset;
let temporalKey;
let bridge;
let loading = false;

function clock() {
  return wallClock(new Date(clockOffset + performance.now()), model.timezone);
}

function hero() {
  const section = el('section', 'hero');
  const content = el('div', 'hero-content');
  const caption = el('div', 'hero-caption');
  caption.append(el('span', 'hero-line'), document.createTextNode(model.event.organizer));
  const meta = el('div', 'hero-meta');
  for (const [symbol, text] of [
    ['calendar', dateRange(model.event.start, model.event.end)],
    ['pin', model.event.city],
  ]) {
    const part = el('span');
    part.append(icon(symbol), document.createTextNode(text));
    meta.append(part);
  }
  content.append(caption, el('h1', '', model.event.title), el('p', 'hero-subtitle', model.event.subtitle), meta);
  section.append(content);
  return section;
}

function countCard(now) {
  const phase = eventState(model.event, now);
  const card = el('aside', 'card count-card');
  const badge = el('div', 'tile-icon');
  badge.append(icon('clock'));
  const copy = el('div');
  if (phase.phase === 'ended') {
    copy.append(el('p', 'eyebrow', 'Совещание завершено'), el('strong', '', model.welcome.thanks));
  } else if (phase.phase === 'ongoing' || phase.phase === 'today') {
    copy.append(el('p', 'eyebrow', 'Деловая программа'), el('strong', '', phase.phase === 'today' ? 'Совещание начинается сегодня' : 'Совещание проходит'));
  } else {
    copy.append(el('p', 'eyebrow', 'До начала совещания'), el('strong', '', phase.label));
  }
  card.append(badge, copy);
  return card;
}

function welcome() {
  const frame = el('div', 'enter');
  frame.append(hero());
  const grid = el('div', 'feature-grid');
  const intro = el('section', 'card intro-card');
  intro.append(el('p', 'eyebrow', 'Участникам совещания'), el('h2', '', 'Добро пожаловать!'));
  intro.append(el('p', 'muted', 'Зарегистрируйтесь, чтобы открыть программу совещания и личный профиль.'));
  intro.append(button('Начать регистрацию', 'primary', () => show('registration'), 'arrow'));
  if (demo) intro.append(el('p', 'demo-note', 'Демонстрационный режим · вымышленные участники'));
  const side = el('div', 'side-stack');
  const dates = el('section', 'card tile');
  const marker = el('div', 'tile-icon');
  marker.append(icon('calendar'));
  const copy = el('div');
  copy.append(el('h2', '', 'Период сопровождения'), el('p', 'muted', dateRange(model.event.arrival, model.event.departure)));
  dates.append(marker, copy);
  side.append(dates, countCard(clock()));
  grid.append(intro, side);
  frame.append(grid);
  return frame;
}

function home() {
  const now = clock();
  const frame = el('div', 'enter');
  frame.append(hero());
  const grid = el('div', 'feature-grid');
  const speech = el('section', 'card intro-card');
  speech.append(el('p', 'eyebrow', 'Приветствие организатора'), el('h2', '', model.welcome.greeting));
  for (const paragraph of model.welcome.speech) speech.append(el('p', 'muted', paragraph));
  const side = el('div', 'side-stack');
  const program = el('button', 'card tile link-tile');
  program.type = 'button';
  program.addEventListener('click', () => show('schedule'));
  const marker = el('div', 'tile-icon');
  marker.append(icon('list'));
  const title = el('div');
  title.append(el('strong', '', 'Программа совещания'), el('span', 'muted', dateRange(model.event.arrival, model.event.departure)));
  program.append(marker, title, icon('arrow'));
  side.append(program, countCard(now), nextCard(now));
  grid.append(speech, side);
  frame.append(grid);
  return frame;
}

function nextCard(now) {
  const {current, upcoming} = milestones(model.schedule, now);
  const item = current || upcoming;
  const card = el('section', 'card next-card');
  card.append(el('p', 'eyebrow', current ? 'Сейчас по программе' : 'Ближайшее мероприятие'));
  if (item) {
    card.append(el('h2', '', item.title), el('p', 'muted', `${dateLabel(item.date, {day: 'numeric', month: 'long'})} · ${timeLabel(item)}`));
    card.append(button('Открыть день', 'text-button', () => {
      selectedDay = item.date;
      show('schedule');
    }, 'arrow'));
  } else {
    const ended = now.date > model.event.departure;
    card.append(el('p', 'muted', ended ? 'Период сопровождения завершён.' : 'Расписание уточняется.'));
  }
  return card;
}

function profile() {
  const frame = el('section', 'enter');
  const heading = el('div', 'page-title');
  heading.append(el('p', 'eyebrow', 'Участник совещания'), el('h1', '', 'Профиль'));
  frame.append(heading);
  const card = el('div', 'card profile-card');
  const person = el('div', 'profile-person');
  const avatar = el('div', 'tile-icon');
  avatar.append(icon('user'));
  const labels = el('div');
  labels.append(el('h2', '', model.profile.full_name), el('p', 'muted', model.profile.position));
  person.append(avatar, labels);
  const badge = el('span', 'badge highlight', 'Зарегистрирован');
  badge.prepend(icon('check'));
  card.append(person, detailList([
    ['ОСТ', model.profile.organization],
    ['Статус регистрации', badge],
    ['Даты совещания', dateRange(model.event.start, model.event.end)],
  ]), el('p', 'muted profile-note', 'Для изменения данных обратитесь к организатору.'));
  frame.append(card);
  return frame;
}

function updateTemporalKey() {
  if (!['home', 'welcome', 'schedule'].includes(screen)) return;
  const now = clock();
  const {current, upcoming} = milestones(model.schedule, now);
  const state = eventState(model.event, now);
  const key = JSON.stringify(screen === 'schedule' ? [current?.id, upcoming?.id] : [state, current?.id, upcoming?.id]);
  if (temporalKey && temporalKey !== key) {
    if (screen === 'schedule') render();
    else {
      main.querySelector('.count-card')?.replaceWith(countCard(now));
      main.querySelector('.next-card')?.replaceWith(nextCard(now));
    }
  }
  temporalKey = key;
}

function render() {
  if (screen === 'registration') {
    const root = el('section', 'card registration enter');
    main.replaceChildren(root);
    registration(root, {
      inviteRequired: model.invite_required, bridge,
      onCancel: () => show('welcome'),
      onRegistered: data => {
        model.profile = data.profile;
        model.welcome.greeting = data.greeting;
        show('home');
      },
      onSessionError: showError,
    });
  } else if (screen === 'schedule') {
    main.replaceChildren(scheduleScreen(model, clock(), selectedDay, date => {
      selectedDay = date;
      render();
      [...main.querySelectorAll('.date-tab')].find(tab => tab.dataset.date === date)?.focus({preventScroll: true});
    }));
  } else {
    main.replaceChildren({welcome, home, profile}[screen]());
  }
}

function show(target) {
  screen = target;
  if (target === 'schedule' && !selectedDay) {
    const now = clock();
    selectedDay = model.schedule.find(day => day.date === now.date)?.date
      || model.schedule.find(day => day.date === model.event.start)?.date;
  }
  header.hidden = false;
  main.hidden = false;
  nav.hidden = !model.profile;
  profileButton.hidden = !model.profile;
  document.body.classList.toggle('with-nav', !!model.profile);
  for (const tab of nav.querySelectorAll('button')) {
    if (tab.dataset.screen === target) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  }
  temporalKey = null;
  render();
  updateTemporalKey();
  window.scrollTo(0, 0);
  if (target !== 'registration') {
    const heading = main.querySelector('h1');
    heading.tabIndex = -1;
    heading.focus({preventScroll: true});
  }
}

function showError(error) {
  byId('splash').hidden = true;
  byId('load-error-message').textContent = error.message;
  byId('load-error').hidden = false;
  nav.hidden = true;
  header.hidden = true;
  main.hidden = true;
  byId('retry').focus();
}

async function start() {
  if (loading) return;
  loading = true;
  byId('load-error').hidden = true;
  byId('splash').hidden = false;
  try {
    demo = await connect();
    bridge = demo ? null : window.WebApp;
    model = await request('/api/bootstrap');
    clockOffset = Date.parse(model.now) - performance.now();
    document.title = model.event.project;
    byId('header-year').textContent = model.event.start.slice(0, 4);
    byId('splash').hidden = true;
    show(model.profile ? 'home' : 'welcome');
  } catch (error) {
    showError(error);
  } finally {
    loading = false;
  }
}

nav.addEventListener('click', event => {
  const tab = event.target.closest('[data-screen]');
  if (tab) show(tab.dataset.screen);
});
profileButton.addEventListener('click', () => show('profile'));
byId('retry').addEventListener('click', start);
setInterval(() => { if (model && !main.hidden) updateTemporalKey(); }, 15000);
start();
