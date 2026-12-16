import {post, request} from './api.js';
import {button, detailList, el, icon} from './ui.js';

const steps = ['Организация', 'Участник', 'Должность', 'Подтверждение'];

function picker(label, items, selected, onSelect) {
  const field = el('div', 'picker-field');
  const searchLabel = el('label', 'field-label', label);
  searchLabel.htmlFor = 'registration-search';
  const search = el('div', 'search-wrap');
  const input = el('input');
  input.id = searchLabel.htmlFor;
  input.type = 'search';
  input.placeholder = label;
  input.autocomplete = 'off';
  search.append(icon('search'), input);

  const selectLabel = el('label', 'sr-only', 'Результаты поиска');
  selectLabel.htmlFor = 'registration-options';
  const select = el('select');
  select.id = selectLabel.htmlFor;
  const status = el('p', 'field-status');
  status.setAttribute('role', 'status');
  const normalize = text => text.toLocaleLowerCase('ru').replace(/ё/g, 'е');
  const update = () => {
    const words = normalize(input.value.trim()).split(/\s+/);
    const results = items.filter(item => words.every(word => normalize(item.label).includes(word)));
    const placeholder = el('option', '', results.length ? 'Выберите из списка' : 'Ничего не найдено');
    placeholder.value = '';
    placeholder.disabled = true;
    select.replaceChildren(placeholder);
    for (const item of results) {
      const option = el('option', '', item.label);
      option.value = item.id;
      select.append(option);
    }
    select.value = results.some(item => item.id === selected) ? selected : '';
    select.disabled = !results.length;
    status.textContent = results.length ? '' : 'Попробуйте изменить запрос.';
    onSelect(select.value);
  };
  input.addEventListener('input', update);
  select.addEventListener('change', () => { selected = select.value; onSelect(selected); });
  field.append(searchLabel, search, selectLabel, select, status);
  return {field, update};
}

export function registration(root, {inviteRequired, onCancel, onRegistered, onSessionError, bridge}) {
  let step = 0;
  let organizations = [];
  let people = [];
  let orgId = '';
  let personId = '';
  let invite = '';
  let pending = false;

  const progress = el('ol', 'stepper');
  const body = el('div', 'registration-body');
  const error = el('p', 'form-error');
  error.setAttribute('role', 'alert');
  const actions = el('div', 'form-actions');
  const title = el('h1', '');
  title.tabIndex = -1;
  const label = el('p', 'eyebrow', 'Регистрация участника');
  root.append(label, title, progress, body, error, actions);

  const exit = () => {
    bridge?.BackButton?.offClick(back);
    bridge?.BackButton?.hide();
  };
  const back = () => {
    if (pending) return;
    if (step === 0) {
      exit();
      onCancel();
    } else {
      step -= 1;
      render();
    }
  };
  bridge?.BackButton?.onClick(back);
  bridge?.BackButton?.show();

  async function load(work, next) {
    pending = true;
    error.textContent = '';
    root.setAttribute('aria-busy', 'true');
    actions.querySelectorAll('button').forEach(item => { item.disabled = true; });
    try {
      const result = await work();
      if (root.isConnected) next(result);
    } catch (failure) {
      if (failure.status === 401) {
        exit();
        onSessionError(failure);
        return;
      }
      error.textContent = failure.message;
    } finally {
      pending = false;
      root.removeAttribute('aria-busy');
      const previous = actions.querySelector('.secondary');
      if (previous) previous.disabled = false;
      const nextButton = actions.querySelector('.primary');
      if (nextButton) nextButton.refreshDisabled();
    }
  }

  async function submit() {
    if (step === 0) {
      await load(() => post(`/api/organizations/${encodeURIComponent(orgId)}/participants`, {invite: invite.trim() || null}), data => {
        people = data.items;
        if (!people.some(item => item.id === personId) || !people.length) personId = '';
        step = 1;
        render();
      });
    } else if (step < 3) {
      step += 1;
      render();
    } else {
      await load(() => post('/api/register', {organization_id: orgId, participant_id: personId, invite: invite.trim() || null}), data => {
        exit();
        onRegistered(data);
      });
    }
  }

  function render() {
    error.textContent = '';
    body.classList.remove('enter');
    body.replaceChildren();
    progress.replaceChildren(...steps.map((name, index) => {
      const item = el('li', index < step ? 'done' : '');
      item.append(el('span', 'step-index', String(index + 1)), el('span', 'step-name', name));
      if (index === step) item.setAttribute('aria-current', 'step');
      return item;
    }));
    const previous = button('Назад', 'secondary', back);
    previous.prepend(icon('back'));
    const next = button(step === 3 ? 'Подтвердить данные' : 'Продолжить', 'primary', submit, step === 3 ? 'check' : 'arrow');
    next.refreshDisabled = () => {
      next.disabled = pending || (step === 0 && (!orgId || (inviteRequired && !invite.trim())))
        || (step === 1 && !personId);
    };
    actions.replaceChildren(previous, next);
    const person = people.find(item => item.id === personId);
    const organization = organizations.find(item => item.id === orgId);
    title.textContent = ['Выберите Вашу организацию', 'Выберите Ваше ФИО', 'Проверьте должность', 'Подтвердите данные'][step];
    if (step === 0 && !organizations.length) {
      actions.replaceChildren(previous);
      body.append(el('p', 'muted', 'Загружаем список организаций…'));
    } else if (step === 0) {
      const pick = picker('Поиск по названию организации', organizations.map(item => ({...item, label: item.name})), orgId, id => {
        if (orgId !== id) personId = '';
        orgId = id;
        next.refreshDisabled();
      });
      body.append(pick.field);
      if (inviteRequired) {
        const field = el('div', 'invite-field');
        const label = el('label', 'field-label', 'Индивидуальный код приглашения');
        label.htmlFor = 'invite';
        const input = el('input');
        input.id = label.htmlFor;
        input.autocomplete = 'off';
        input.setAttribute('autocapitalize', 'none');
        input.spellcheck = false;
        input.maxLength = 128;
        input.value = invite;
        input.addEventListener('input', () => { invite = input.value; next.refreshDisabled(); });
        field.append(label, input, el('p', 'field-status', 'Код предоставляется организатором.'));
        body.append(field);
      }
      pick.update();
    } else if (step === 1 && people.length) {
      const pick = picker('Поиск по фамилии, имени и отчеству', people.map(item => ({...item, label: item.full_name})), personId, id => {
        personId = id;
        next.refreshDisabled();
      });
      body.append(pick.field);
      pick.update();
    } else if (step === 1) {
      body.append(el('p', 'muted', 'В этой организации нет участников, доступных для регистрации. Проверьте выбор или обратитесь к организатору.'));
    } else if (step === 2) {
      body.append(detailList([['Должность', person.position]]));
      body.append(el('p', 'muted', 'Если должность требует уточнения, обратитесь к организатору.'));
    } else {
      body.append(detailList([['ФИО', person.full_name], ['Должность', person.position], ['Организация', organization.name]]));
    }
    next.refreshDisabled();
    body.classList.add('enter');
    title.focus({preventScroll: true});
  }

  function getOrganizations() {
    load(() => request('/api/organizations'), payload => {
      organizations = payload.items;
      if (!organizations.length) {
        body.replaceChildren(el('p', 'muted', 'Организации пока недоступны. Обратитесь к организатору.'));
        return;
      }
      render();
    }).then(() => {
      if (!organizations.length && error.textContent && root.isConnected) {
        actions.append(button('Повторить', 'primary', () => {
          actions.lastElementChild.remove();
          getOrganizations();
        }));
      }
    });
  }

  render();
  getOrganizations();
}
