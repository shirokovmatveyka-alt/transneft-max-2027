let headers;

export async function connect() {
  const {demo} = await request('/api/mode', {}, {});
  if (demo) {
    let id;
    try {
      id = localStorage.getItem('conference-demo-id');
      if (!id) {
        id = crypto.randomUUID();
        localStorage.setItem('conference-demo-id', id);
      }
    } catch {
      throw new Error('Откройте HTTPS-версию демонстрации и разрешите браузеру сохранять данные сайта.');
    }
    headers = {'X-Demo-Session': id};
    return true;
  }
  if (!window.WebApp) {
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      const timer = setTimeout(() => {
        script.remove();
        reject(new Error('MAX Bridge загружается слишком долго. Повторите попытку.'));
      }, 7000);
      script.src = 'https://st.max.ru/js/max-web-app.js';
      script.onload = () => { clearTimeout(timer); resolve(); };
      script.onerror = () => {
        script.remove();
        clearTimeout(timer);
        reject(new Error('Сервис MAX Bridge недоступен. Проверьте подключение.'));
      };
      document.head.append(script);
    });
  }
  if (!window.WebApp?.initData) {
    throw new Error('Откройте мини-приложение кнопкой в чате MAX.');
  }
  headers = {'X-MAX-Init-Data': window.WebApp.initData};
  return false;
}

export async function request(path, options = {}, auth = headers) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    let response;
    try {
      response = await fetch(path, {
        ...options, credentials: 'omit', cache: 'no-store', signal: controller.signal,
        headers: {...auth, ...(options.body ? {'Content-Type': 'application/json'} : {})},
      });
    } catch {
      throw new Error('Сервер недоступен. Проверьте подключение и повторите попытку.');
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.detail || 'Не удалось выполнить запрос. Повторите попытку.');
      error.status = response.status;
      throw error;
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

export function post(path, data) {
  return request(path, {method: 'POST', body: JSON.stringify(data)});
}
