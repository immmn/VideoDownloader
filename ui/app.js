// Інтерфейс Video Downloader. Python-частина доступна як window.pywebview.api (див. app.py).
"use strict";

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;
const URL_RE = /https?:\/\/[^\s"'<>]+/g;

// ---------- іконки ----------
const ICONS = {
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  winMin: '<path d="M5 12h14"/>',
  winMax: '<rect x="5.5" y="5.5" width="13" height="13" rx="2"/>',
  winRestore: '<rect x="5" y="8" width="11" height="11" rx="2"/><path d="M8.5 5.5h8a2 2 0 0 1 2 2v8"/>',
  chevron: '<path d="M6 9l6 6 6-6"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  play: '<path class="f" d="M8 5.5v13l11-6.5z"/>',
  folder: '<path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h4l2 2h9A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
  retry: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3"/>',
  music: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
};
function icon(name) {
  const body = ICONS[name];
  const fill = body.includes('class="f"');
  return `<svg class="i${fill ? " fill" : ""}" viewBox="0 0 24 24">${body}</svg>`;
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---------- стан ----------
const S = {
  settings: {}, choices: {}, tools: {}, ytdlp: "", toolsProgress: null,
  jobs: new Map(),  // id → {id, url, state, text, title, meta, thumb, path, value, ptext, formats}
  order: [],        // id задач зверху вниз
  history: [],
  tab: "queue",
  view: "main",
};
const ACTIVE = ["waiting", "probing", "choose", "running"];
const CHIP = {
  waiting: "У черзі", probing: "Аналіз", choose: "Виберіть якість", running: "",
  done: "Готово", error: "Помилка", cancelled: "Скасовано",
};

// ---------- запуск ----------
window.addEventListener("pywebviewready", async () => {
  try {
    const data = await api().init();
    S.settings = data.settings;
    S.choices = data.choices;
    S.tools = data.tools;
    S.ytdlp = data.ytdlp;
    S.history = data.history;
    S.cookieFile = data.cookie_file;
    S.account = null;  // перевіряється при відкритті «Акаунт»
    buildStatic();
    renderAll();
    renderQueue();
    renderHistory();
  } finally {
    finishBoot();  // навіть якщо щось пішло не так — інтерфейс має з'явитися
  }
  poll();
  api().check_updates();
  if (!S.tools.ffmpeg || !S.tools.deno) installTools();  // новий ПК — докачуємо одразу
  checkClipboard();
  $("url").focus();
});

// ---------- заставка ----------
// Чекає, поки стрілка «приземлиться» (якщо програма завантажилась швидше), потім логотип
// летить на своє місце в шапці бокової панелі, а панелі проявляються.
const BOOT_MIN = 780;  // мс від відкриття сторінки
function finishBoot() {
  const splash = $("splash");
  if (!splash) return;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  setTimeout(() => {
    document.body.classList.remove("booting");
    if (reduced) return splash.remove();
    document.body.classList.add("landing");
    const timing = { duration: 650, easing: "cubic-bezier(0.5, 0, 0.15, 1)", fill: "forwards" };
    // логотип: центр у центр
    const logo = splash.querySelector(".splash-logo");
    let a = logo.getBoundingClientRect(), b = document.querySelector(".brand .logo").getBoundingClientRect();
    const flight = logo.animate([
      { transform: "none" },
      { transform: `translate(${b.left + b.width / 2 - (a.left + a.width / 2)}px, ${b.top + b.height / 2 - (a.top + a.height / 2)}px) scale(${b.width / a.width})`,
        filter: "drop-shadow(0 5px 10px rgba(226, 120, 42, 0.45))" },
    ], timing);
    // назва: лівий край до лівого краю, розмір — як у шапці
    const name = splash.querySelector(".splash-name"), h1 = document.querySelector(".brand h1");
    a = name.getBoundingClientRect(); b = h1.getBoundingClientRect();
    const scale = parseFloat(getComputedStyle(h1).fontSize) / parseFloat(getComputedStyle(name).fontSize);
    name.animate([
      { transform: "none" },
      { transform: `translate(${b.left - a.left}px, ${b.top + b.height / 2 - (a.top + a.height / 2)}px) scale(${scale})` },
    ], timing);
    flight.onfinish = () => {
      document.body.classList.remove("landing");
      splash.remove();
    };
  }, reduced ? 0 : Math.max(0, BOOT_MIN - performance.now()));
}

function buildStatic() {
  buildWindowChrome();
  $("menuBtn").innerHTML = icon("menu");
  $("goBtn").innerHTML = icon("arrow");
  document.querySelector("#dirBtn .go").innerHTML = icon("arrow");
  $("searchIcon").innerHTML = icon("search");
  document.querySelectorAll(".collapse-btn").forEach((b) => {
    b.innerHTML = icon("chevron");
    b.onclick = () => b.setAttribute("aria-expanded", !$(b.dataset.collapse).classList.toggle("collapsed"));
  });

  $("menuBtn").onclick = () => setView(S.view === "main" ? "settings" : "main");
  $("primaryBtn").onclick = () => (S.view === "main" ? submit() : setView("main"));
  $("goBtn").onclick = submit;
  $("url").addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  $("url").addEventListener("paste", (e) => {
    // багаторядковий текст у полі склеюється в один рядок — залишаємо лише посилання
    const text = e.clipboardData.getData("text");
    const urls = text.match(URL_RE);
    if (!urls) return;
    e.preventDefault();
    const input = $("url");
    const before = input.value.slice(0, input.selectionStart).trimEnd();
    const after = input.value.slice(input.selectionEnd).trimStart();
    input.value = [before, ...new Set(urls), after].filter(Boolean).join(" ");
    hint(`Посилань: ${input.value.match(URL_RE).length} — натисніть Enter`);
  });

  $("dirBtn").onclick = async () => { await api().choose_dir(); S.settings = await api().save_settings({}); renderDir(); };
  $("openDirBtn").onclick = () => api().open_dir();
  $("footDir").onclick = () => api().open_dir();
  // cookies.txt можна просто перетягнути у вікно
  document.addEventListener("dragover", (e) => {
    if (e.dataTransfer.types.includes("Files")) e.preventDefault();
  });
  document.addEventListener("drop", async (e) => {
    const file = e.dataTransfer.files[0];
    if (!file) return;
    e.preventDefault();
    if (file.size > 5e6) return toast("Файл завеликий для cookies.txt");
    importCookies(await api().cookies_import_text(await file.text()));
  });

  document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => setTab(t.dataset.tab)));
  $("clearBtn").onclick = clearFinished;
  $("cancelAllBtn").onclick = () => api().cancel_all();
  $("search").addEventListener("input", renderHistory);
  $("historyClearBtn").onclick = async () => {
    if (!S.history.length) return;
    if (!(await confirmBox("Очистити історію?", "Список буде очищено. Самі файли залишаться на диску.", "Очистити", true))) return;
    await api().history_clear();
    S.history = [];
    renderHistory();
  };

  window.addEventListener("focus", checkClipboard);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
}

// ---------- вікно: власний заголовок, кнопки, зміна розміру ----------
function buildWindowChrome() {
  const setMax = (maxed) => {
    document.body.classList.toggle("maxed", maxed);
    $("winMax").innerHTML = icon(maxed ? "winRestore" : "winMax");
    $("winMax").title = maxed ? "Відновити" : "Розгорнути";
  };
  $("winMin").innerHTML = icon("winMin");
  $("winClose").innerHTML = icon("close");
  setMax(false);
  $("winMin").onclick = () => api().win_minimize();
  $("winMax").onclick = async () => setMax(await api().win_toggle_maximize());
  $("winClose").onclick = () => api().win_close();

  // тягнути можна за порожнє місце вгорі, між панелями і за шапки панелей
  const draggable = (t) => t.matches(".titlebar, .win-btns, .app, .brand, .brand h1, .main-head, .tabs, .head-actions");
  document.addEventListener("mousedown", async (e) => {
    if (e.button !== 0 || e.detail > 1 || !draggable(e.target)) return;
    e.preventDefault();
    setMax(await api().win_drag());
  });
  document.addEventListener("dblclick", async (e) => {
    if (draggable(e.target)) setMax(await api().win_toggle_maximize());
  });
  document.querySelectorAll(".rz").forEach((el) => el.addEventListener("mousedown", (e) => {
    e.preventDefault();
    api().win_resize(el.dataset.edge);
  }));
}

function renderAll() {
  applyTheme();
  renderModes();
  renderQuality();
  renderDir();
  renderAuth();
  renderSegmented("parallel", ["1", "2", "3", "4"], String(S.settings.parallel), (v) => save({ parallel: Number(v) }));
  renderSegmented("themes", S.choices.themes, S.settings.theme, async (v) => { await save({ theme: v }); applyTheme(); });
  renderTools();
  renderPrimary();
}

async function save(changes) {
  S.settings = await api().save_settings(changes);
}

// ---------- бокова панель ----------
function setView(view) {
  S.view = view;
  $("viewMain").className = "view" + (view === "main" ? "" : " off-left");
  $("viewSettings").className = "view" + (view === "settings" ? "" : " off-right");
  $("menuBtn").innerHTML = icon(view === "main" ? "menu" : "close");
  $("menuBtn").title = view === "main" ? "Налаштування" : "Назад";
  renderPrimary();
}

function renderPrimary() {
  $("primaryBtn").innerHTML = S.view === "main" ? `${icon("download")} Завантажити` : "Готово";
}

function applyTheme() {
  const t = S.settings.theme;
  const dark = t === "Темна" || (t === "Системна" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.body.dataset.theme = dark ? "dark" : "light";
}

function renderModes() {
  const notes = ["MP4", "MP3 · FLAC · оригінал"];
  $("modes").innerHTML = S.choices.modes.map((m, i) => `
    <button class="choice${S.settings.mode === m ? " on" : ""}" data-mode="${esc(m)}" aria-pressed="${S.settings.mode === m}">
      <span class="dot">${icon("check")}</span><span class="label">${esc(m)}</span>
      <span class="note">${notes[i]}</span>
    </button>`).join("");
  $("modes").querySelectorAll(".choice").forEach((b) => (b.onclick = async () => {
    await save({ mode: b.dataset.mode });
    renderModes();
    renderQuality();
  }));
}

function isAudio() { return S.settings.mode === S.choices.modes[1]; }

function renderQuality() {
  const s = S.settings;
  const rows = [];
  if (isAudio()) {
    rows.push(selectPill("audio_fmt", "Формат", S.choices.audio));
  } else {
    rows.push(selectPill("res", "Не вище за", S.choices.res));
    rows.push(togglePill("to_h264", "Перекодувати в H.264", "плавно в будь-якому плеєрі"));
    rows.push(togglePill("subs", "Субтитри", "вшити у відео"));
    if (s.subs) {
      rows.push(`<div class="sub"><label class="field"><input id="subsLangs" spellcheck="false"
        value="${esc(s.subs_langs)}" placeholder="Мови: uk, en"></label></div>`);
    }
  }
  rows.push(togglePill("manual", "Вибирати якість вручну", "показати список форматів"));
  rows.push(togglePill("playlist", "Весь плейлист", "якщо посилання на плейлист"));
  $("quality").innerHTML = rows.join("");

  $("quality").querySelectorAll("[data-select]").forEach((b) => {
    const key = b.dataset.select;
    const values = key === "res" ? S.choices.res : S.choices.audio;
    b.onclick = () => openMenu(b, values, s[key], async (v) => { await save({ [key]: v }); renderQuality(); });
  });
  $("quality").querySelectorAll("[data-toggle]").forEach((b) => {
    b.onclick = async () => { await save({ [b.dataset.toggle]: !S.settings[b.dataset.toggle] }); renderQuality(); };
  });
  const langs = $("subsLangs");
  if (langs) langs.addEventListener("change", () => save({ subs_langs: langs.value }));
}

function selectPill(key, label, values) {
  return `<button class="pill filled" data-select="${key}" title="${esc(label)}">
    <span class="v"><span class="k">${esc(label)}:</span> ${esc(S.settings[key])}</span>${icon("chevron")}</button>`;
}

function togglePill(key, label, title) {
  return `<button class="pill${S.settings[key] ? " on" : ""}" data-toggle="${key}" title="${esc(title)}" role="switch" aria-checked="${!!S.settings[key]}">
    <span class="v">${esc(label)}</span><span class="switch"></span></button>`;
}

function renderSegmented(id, values, current, onPick) {
  const el = $(id);
  el.innerHTML = values.map((v) => `<button data-v="${esc(v)}" class="${v === current ? "on" : ""}" aria-pressed="${v === current}">${esc(v)}</button>`).join("");
  el.querySelectorAll("button").forEach((b) => (b.onclick = () => {
    el.querySelectorAll("button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
    onPick(b.dataset.v);
  }));
}

function renderDir() {
  const dir = S.settings.out_dir;
  $("dirText").textContent = "‎" + dir;  // ‎ — щоб rtl-обрізання не перекрутило шлях
  $("dirBtn").title = dir;
  $("footDir").innerHTML = `${icon("folder")}<span>‎${esc(dir)}</span>`;
}

// ---------- вхід у акаунт ----------
// «Акаунт» — вхід у вікні програми; «Файл» — cookies.txt з розширення браузера.
const AUTH = { none: "Без входу", account: "Акаунт", file: "Файл" };

function renderAuth() {
  const auth = S.settings.auth;
  renderSegmented("auth", Object.values(AUTH), AUTH[auth], async (label) => {
    const key = Object.keys(AUTH).find((k) => AUTH[k] === label);
    if (key === "file" && !S.cookieFile) {
      renderAuthBody("file");  // файлу ще немає — спершу показуємо, як його додати
      return;
    }
    await save({ auth: key });
    renderAuth();
  });
  renderAuthBody(auth);
}

function renderAuthBody(mode) {
  const box = $("authBody");
  if (mode === "none") {
    box.innerHTML = `<div class="hint">Потрібен для приватних відео, 18+ і коли YouTube пише
      «підтвердіть, що ви не бот». Для звичайних відео вхід не потрібен.</div>`;
  } else if (mode === "account") {
    const st = S.account;
    const any = st && Object.values(st).some(Boolean);
    box.innerHTML = `<div class="sites">${Object.entries(S.choices.sites).map(([k, name]) => `
      <button class="site${st && st[k] ? " on" : ""}" data-site="${k}">
        <span class="status-dot${st && st[k] ? "" : " off"}"></span><span class="name">${esc(name)}</span>
        <span class="state">${!st ? "…" : st[k] ? "Ви увійшли" : "Увійти"}</span></button>`).join("")}</div>
      <div class="hint">Увійдіть один раз у вікні, що відкриється, і закрийте його. Програма зберігає
        лише сеанс входу, не пароль. Google не пускає? Скористайтеся «Файл».</div>
      ${any ? `<div class="row-links"><button class="link" id="logoutBtn">Вийти з усіх акаунтів</button></div>` : ""}`;
    box.querySelectorAll("[data-site]").forEach((b) => (b.onclick = async () => {
      await api().account_login(b.dataset.site, document.body.dataset.theme === "dark");
      if (S.settings.auth !== "account") { await save({ auth: "account" }); renderAuth(); }
    }));
    if ($("logoutBtn")) $("logoutBtn").onclick = async () => {
      if (!(await confirmBox("Вийти з усіх акаунтів?", "Програма забуде вхід на всіх сайтах. Увійти можна буде знову.", "Вийти", true))) return;
      S.account = await api().account_logout();
      renderAuthBody("account");
    };
    if (!st) refreshAccount();
  } else {
    const f = S.cookieFile;
    box.innerHTML = f
      ? `<div class="file-card"><b>cookies.txt</b><span>${esc(f.sites.length ? f.sites.join(", ") : `сайтів: ${f.domains}`)}
          · від ${esc(f.date)}</span></div>
         <div class="row-links"><button class="link" id="cookiePick">Замінити</button>
           <button class="link" id="cookieGuide">Як отримати?</button>
           <button class="link danger" id="cookieRemove">Видалити</button></div>`
      : `<button class="drop" id="cookiePick">${icon("download")}<span>Виберіть файл cookies.txt<br>
           <small>або перетягніть його у вікно</small></span></button>
         <div class="row-links"><button class="link" id="cookieGuide">Як отримати файл?</button></div>`;
    $("cookiePick").onclick = async () => importCookies(await api().cookies_pick());
    $("cookieGuide").onclick = cookieGuide;
    if ($("cookieRemove")) $("cookieRemove").onclick = async () => {
      if (!(await confirmBox("Видалити cookies.txt?", "Файл cookies.txt з папки програми буде переміщено в Кошик.", "Видалити", true))) return;
      S.settings = await api().cookies_remove();
      S.cookieFile = null;
      renderAuth();
    };
  }
}

async function refreshAccount() {
  S.account = await api().account_status();
  if (S.settings.auth === "account") renderAuthBody("account");
}

function importCookies(res) {
  if (!res) return;  // вибір файлу скасовано
  if (res.error) return confirmBox("Не вдалося додати файл", res.error, null);
  S.cookieFile = res;
  S.settings.auth = "file";
  renderAuth();
  toast("Cookies збережено в папці програми");
}

function cookieGuide() {
  const store = "https://chromewebstore.google.com/detail/cclelndahbckbenkjhflpdbgdldlbecc";
  infoBox("Як отримати cookies.txt", `<ol class="steps">
    <li>Встановіть у Chrome або Edge розширення
      <button class="link" id="extLink">Get cookies.txt LOCALLY</button>.</li>
    <li>Відкрийте сайт (наприклад, YouTube) і увійдіть у свій акаунт.</li>
    <li>Натисніть значок розширення → <b>Export</b>. Браузер збереже файл cookies.txt.</li>
    <li>Перетягніть цей файл у вікно програми або натисніть «Виберіть файл».
      Програма збереже копію у своїй папці — оригінал можна видалити.</li></ol>
    <p class="note">Для YouTube експортуйте з вікна інкогніто і одразу закрийте його: так cookies довше
      не застаріють. Не передавайте файл іншим — це ключ до вашого акаунта.</p>`);
  $("extLink").onclick = () => api().open_url(store);
}

// ffmpeg і JS-рушій (Deno): на новому ПК докачуються самі при першому запуску
function renderTools(progress) {
  S.toolsProgress = progress || null;
  const t = S.tools;
  const row = (ok, name, note) => `<div class="ffmpeg-box"><span class="status-dot${ok ? "" : " bad"}"></span>
    <span style="flex:1"><b>${name}</b> — ${ok ? note : "не знайдено"}</span></div>`;
  let html = row(t.ffmpeg, "ffmpeg", "якість вище 360p, склеювання, перекодування")
    + row(t.deno, "JS-рушій", "потрібен для YouTube")
    + `<div class="hint">yt-dlp ${esc(S.ytdlp)}</div>`;
  if (progress) {
    html += `<div class="ffmpeg-box"><span class="mini-bar"><i style="width:${(progress.value ?? 0) * 100}%"></i></span>
      <span style="flex:1">${esc(progress.text)}</span><button class="link" id="toolsStop">Скасувати</button></div>`;
  } else if (!t.ffmpeg || !t.deno) {
    html += `<div class="row-links"><button class="link" id="toolsGet">Завантажити відсутнє</button></div>`;
  }
  $("toolsBox").innerHTML = html;
  if ($("toolsStop")) $("toolsStop").onclick = () => api().tools_stop();
  if ($("toolsGet")) $("toolsGet").onclick = installTools;
  updateStatus();
}

function installTools() {
  api().tools_install();
  renderTools({ value: 0, text: "Підключення…" });
}

// ---------- додавання ----------
async function submit() {
  let text = $("url").value.trim();
  if (!text) {
    text = await api().paste();  // порожнє поле — беремо посилання з буфера обміну
    if (!(text.match(URL_RE))) return hint("Вставте посилання на відео", true);
  }
  const res = await api().add(text);
  poll();
  if (res.error) return hint(res.error, true);
  $("url").value = "";
  hint(res.added === 1 ? "Додано до черги" : `Додано до черги: ${res.added}`);
  setTab("queue");
}

async function checkClipboard() {
  if (!window.pywebview || $("url").value.trim()) return;
  const urls = await api().clipboard_urls();
  if (urls && !$("url").value.trim()) {
    $("url").value = urls;
    hint("Посилання з буфера обміну — натисніть Enter");
  }
}

function hint(text, error = false) {
  const h = $("hint");
  h.textContent = text;
  h.classList.toggle("error", error);
}

// ---------- події від Python ----------
// poll() можна викликати й поза чергою (після дії користувача) — тоді нова картка з'явиться одразу
let pollTimer = null, polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  clearTimeout(pollTimer);
  try {
    const events = await api().poll();
    for (const ev of events) handle(ev);
  } catch (e) {
    console.error(e);
  }
  polling = false;
  // поки щось качається — часто, у спокої — рідше
  const busy = S.toolsProgress || [...S.jobs.values()].some((j) => ACTIVE.includes(j.state));
  pollTimer = setTimeout(poll, busy ? 150 : 600);
}

function handle(ev) {
  if (ev.kind === "added") return addJobs(ev.jobs);
  if (ev.kind === "tools") return toolsEvent(ev);
  if (ev.kind === "update") return toast(ev.text);
  if (ev.kind === "account") {
    S.account = ev.status;
    if (S.settings.auth === "account") renderAuthBody("account");
    return;
  }
  const job = S.jobs.get(ev.id);
  if (!job) return;
  if (ev.kind === "progress") {
    job.value = ev.value;
    if (ev.text) job.ptext = ev.text;
    return updateProgress(job);
  }
  if (ev.kind === "state") {
    job.state = ev.state;
    job.text = ev.text;
    job.ptext = "";
    if (ev.path) job.path = ev.path;
    if (ev.state === "done") job.value = 1;
    if (ev.history) {
      S.history.unshift({ ...ev.history, exists: true });
      renderHistory();
    }
  } else if (ev.kind === "info") {
    Object.assign(job, { title: ev.title, meta: ev.meta, thumb: ev.thumb || job.thumb });
  } else if (ev.kind === "formats") {
    job.formats = ev.options;
  }
  renderJob(job);
  updateStatus();
}

function toolsEvent(ev) {
  if ("text" in ev) return renderTools(ev);
  if (ev.done) {
    S.tools = ev.done;
    toast("Компоненти встановлено — доступна максимальна якість");
  } else if (ev.error) {
    S.tools = ev.status;
    toast(ev.error);
  }
  renderTools();
}

// ---------- черга ----------
function addJobs(list) {
  const queue = $("queue");
  const empty = queue.querySelector(".empty");
  if (empty) empty.remove();
  const frag = document.createDocumentFragment();
  for (const j of list) {
    const job = { ...j, state: "waiting", text: "", title: "", meta: "", thumb: "", value: 0, ptext: "" };
    S.jobs.set(job.id, job);
    job.el = document.createElement("div");
    frag.appendChild(job.el);
    renderJob(job);
  }
  // нова порція стає над попередніми, всередині порції — звичайний порядок
  queue.prepend(frag);
  S.order = list.map((j) => j.id).concat(S.order);
  queue.scrollTop = 0;
  updateStatus();
}

function renderJob(job) {
  const st = job.state;
  const el = job.el;
  el.className = `job ${st}`;
  const thumb = thumbHtml(job.thumb, job.audio);
  const showBar = st === "running" || st === "probing";
  const chip = st === "running" ? (job.value != null ? `${Math.round(job.value * 100)}%` : "Обробка") : CHIP[st];
  // у картці — коротко одним абзацом; повний текст помилки — у «Деталях»
  const status = (st === "running" ? (job.ptext || job.text) : job.text || "").replace(/\s*\n+\s*/g, " ");

  const acts = [];
  if (ACTIVE.includes(st)) acts.push(act("close", "cancel", "Скасувати", "danger"));
  if (st === "done" && job.path) {
    acts.push(act("play", "open", "Відкрити", "solid"), act("folder", "reveal", "Показати в папці"),
              act("trash", "trash", "Видалити файл", "danger"));
  }
  if (st === "cancelled" && job.path) acts.push(act("folder", "reveal", "Показати в папці"));
  if (st === "error" || st === "cancelled") acts.push(act("retry", "retry", "Повторити", "solid"));
  if (st === "error" && (job.text || "").length > 90) acts.push(act("info", "details", "Деталі помилки"));
  if (!ACTIVE.includes(st)) acts.push(act("close", "remove", "Прибрати зі списку"));

  el.innerHTML = `
    <div class="thumb">${thumb}</div>
    <div class="job-body">
      <div class="job-title" title="${esc(job.title || job.url)}">${esc(job.title || job.url)}</div>
      <div class="job-meta">${esc(job.meta)}</div>
      ${showBar ? `<div class="bar" role="progressbar" aria-label="Прогрес"><i></i></div>` : ""}
      <div class="job-status">${esc(status)}</div>
    </div>
    <div class="job-side">
      <span class="chip ${st}">${esc(chip)}</span>
      <div class="actions">${acts.join("")}</div>
    </div>
    ${st === "choose" && job.formats ? formatsHtml(job) : ""}`;

  el.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => jobAction(job, b.dataset.act)));
  el.querySelectorAll("[data-fmt]").forEach((b) => (b.onclick = () => {
    api().choose(job.id, job.formats[Number(b.dataset.fmt)].id);
  }));
  updateProgress(job);
}

// Обкладинка поверх значка: якщо картинка не завантажиться, лишиться значок
function thumbHtml(src, audio) {
  const img = src ? `<img src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : "";
  return icon(audio ? "music" : "play") + img;
}

function formatsHtml(job) {
  return `<div class="formats">${job.formats.map((f, i) => `
    <button class="fmt${f.id === null ? " auto" : ""}" data-fmt="${i}">${esc(f.label)}
      ${f.detail ? `<small>${esc(f.detail)}</small>` : ""}</button>`).join("")}</div>`;
}

function act(ic, action, title, cls = "") {
  return `<button class="act ${cls}" data-act="${action}" title="${esc(title)}">${icon(ic)}</button>`;
}

function updateProgress(job) {
  const bar = job.el.querySelector(".bar");
  if (!bar) return;
  const indeterminate = job.state === "probing" || job.value == null;
  bar.classList.toggle("indeterminate", indeterminate);
  const pct = indeterminate ? null : Math.max(0, Math.min(1, job.value)) * 100;
  bar.firstElementChild.style.width = indeterminate ? "" : `${pct}%`;
  if (indeterminate) bar.removeAttribute("aria-valuenow"); else bar.setAttribute("aria-valuenow", Math.round(pct));
  if (job.state === "running") {
    job.el.querySelector(".chip").textContent = job.value != null ? `${Math.round(job.value * 100)}%` : "Обробка";
    job.el.querySelector(".job-status").textContent = job.ptext || job.text;
  }
}

async function jobAction(job, action) {
  if (action === "cancel") return api().cancel(job.id);
  if (action === "open") return (await api().open_path(job.path)) || toast("Файл не знайдено");
  if (action === "reveal") return (await api().reveal(job.path)) || toast("Файл не знайдено");
  if (action === "details") return confirmBox("Помилка", job.text, null);
  if (action === "retry") {
    dropJob(job);
    await api().retry(job.id);
    return poll();
  }
  if (action === "remove") {
    api().remove(job.id);
    return dropJob(job);
  }
  if (action === "trash") {
    const name = job.path.split(/[\\/]/).pop();
    if (!(await confirmBox("Видалити файл?", `Перемістити файл у Кошик?\n\n${name}`, "У Кошик", true))) return;
    const res = await api().trash(job.path);
    if (res.error) return confirmBox("Не вдалося видалити", res.error, null);
    api().remove(job.id);
    dropJob(job);
    markMissing(job.path);
    toast("Файл переміщено в Кошик");
  }
}

function dropJob(job) {
  job.el.remove();
  S.jobs.delete(job.id);
  S.order = S.order.filter((id) => id !== job.id);
  if (!S.jobs.size) renderQueue();
  updateStatus();
}

function clearFinished() {
  api().clear_finished();
  for (const job of [...S.jobs.values()]) if (!ACTIVE.includes(job.state)) dropJob(job);
}

function renderQueue() {
  if (S.jobs.size) return;
  $("queue").innerHTML = `<div class="empty"><div class="ring">${icon("download")}</div>
    <b>Тут з'являться ваші завантаження</b>
    <span>Скопіюйте посилання на відео і натисніть «Завантажити»</span></div>`;
}

// ---------- історія ----------
function setTab(tab) {
  S.tab = tab;
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === tab));
  $("queue").hidden = tab !== "queue";
  $("history").hidden = tab !== "history";
  $("queueActions").hidden = tab !== "queue";
  $("historyActions").hidden = tab !== "history";
  if (tab === "history") refreshHistory();
}

async function refreshHistory() {
  S.history = await api().history_list();  // заодно перевіряє, чи файли ще на місці
  renderHistory();
}

function markMissing(path) {
  S.history.forEach((h) => { if (h.path === path) h.exists = false; });
  renderHistory();
}

function renderHistory() {
  $("historyBadge").textContent = S.history.length || "";
  const q = $("search").value.trim().toLowerCase();
  const items = q ? S.history.filter((h) => (h.title + " " + h.meta + " " + h.url).toLowerCase().includes(q)) : S.history;
  const box = $("history");
  if (!items.length) {
    box.innerHTML = `<div class="empty"><div class="ring">${icon(q ? "search" : "folder")}</div>
      <b>${q ? "Нічого не знайдено" : "Історія порожня"}</b>
      <span>${q ? "Спробуйте інший запит" : "Завершені завантаження зберігаються тут між запусками"}</span></div>`;
    return;
  }
  let lastDay = "";
  const html = [];
  for (const h of items.slice(0, 300)) {
    const day = (h.date || "").slice(0, 10);
    if (day !== lastDay) {
      html.push(`<div class="day">${esc(dayLabel(day))}</div>`);
      lastDay = day;
    }
    const thumb = thumbHtml(h.thumb, h.audio);
    const acts = h.exists
      ? act("play", "open", "Відкрити", "solid") + act("folder", "reveal", "Показати в папці")
      : "";
    html.push(`<div class="job ${h.exists ? "done" : "missing"}" data-h="${esc(h.id)}">
      <div class="thumb">${thumb}</div>
      <div class="job-body">
        <div class="job-title" title="${esc(h.title)}">${esc(h.title)}</div>
        <div class="job-meta">${esc(h.meta)}</div>
        <div class="job-status">${esc((h.date || "").slice(11))}  ·  ${esc((h.summary || "").replace(/^Готово\s+·\s+/, ""))}</div>
      </div>
      <div class="job-side">
        ${h.exists ? "" : `<span class="chip missing">Файл видалено</span>`}
        <div class="actions">${acts}${act("retry", "again", "Завантажити знову (поточні налаштування)")}${act("close", "forget", "Прибрати з історії")}</div>
      </div></div>`);
  }
  box.innerHTML = html.join("");
  box.querySelectorAll("[data-h]").forEach((row) => {
    const h = S.history.find((x) => x.id === row.dataset.h);
    row.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => historyAction(h, b.dataset.act)));
  });
}

async function historyAction(h, action) {
  if (action === "open") return (await api().open_path(h.path)) || markMissing(h.path);
  if (action === "reveal") return (await api().reveal(h.path)) || markMissing(h.path);
  if (action === "again") {
    await api().add(h.url);
    poll();
    toast("Додано до черги");
    return;
  }
  if (action === "forget") {
    await api().history_remove(h.id);
    S.history = S.history.filter((x) => x.id !== h.id);
    renderHistory();
  }
}

function dayLabel(day) {
  const d = new Date(day + "T00:00:00");
  if (isNaN(d)) return day;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const diff = Math.round((today - d) / 864e5);
  if (diff === 0) return "Сьогодні";
  if (diff === 1) return "Вчора";
  return d.toLocaleDateString("uk-UA", { day: "numeric", month: "long", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
}

// ---------- статус ----------
function updateStatus() {
  const jobs = [...S.jobs.values()];
  const count = (...st) => jobs.filter((j) => st.includes(j.state)).length;
  const running = count("running"), waiting = count("waiting", "probing", "choose"), done = count("done"), errors = count("error");
  $("queueBadge").textContent = running + waiting || "";
  const parts = [];
  if (running) parts.push(`качається: ${running}`);
  if (waiting) parts.push(`очікує: ${waiting}`);
  if (done) parts.push(`готово: ${done}`);
  if (errors) parts.push(`помилок: ${errors}`);
  const dot = $("statusDot");
  if (S.toolsProgress) {
    dot.className = "status-dot";
    $("statusText").textContent = "Завантаження компонентів · " + S.toolsProgress.text;
  } else if (!S.tools.ffmpeg || !S.tools.deno) {
    dot.className = "status-dot bad";
    $("statusText").textContent = !S.tools.ffmpeg
      ? "ffmpeg не знайдено — YouTube лише до 360p. Встановіть у налаштуваннях (☰)"
      : "Немає JS-рушія — YouTube може не працювати. Встановіть у налаштуваннях (☰)";
  } else {
    dot.className = "status-dot";
    $("statusText").textContent = parts.join("  ·  ") || "Готово до роботи";
  }
}

// ---------- спливаючі елементи ----------
let menuEl = null;
function openMenu(anchor, values, current, onPick) {
  closeMenu();
  menuEl = document.createElement("div");
  menuEl.className = "menu";
  menuEl.setAttribute("role", "menu");
  menuEl.innerHTML = values.map((v, i) => `<button data-i="${i}" class="${v === current ? "on" : ""}" role="menuitemradio" aria-checked="${v === current}">${icon("check")}${esc(v)}</button>`).join("");
  document.body.appendChild(menuEl);
  const r = anchor.getBoundingClientRect();
  menuEl.style.minWidth = r.width + "px";
  const below = r.bottom + 8 + menuEl.offsetHeight < window.innerHeight;
  menuEl.style.left = r.left + "px";
  menuEl.style.top = (below ? r.bottom + 8 : r.top - 8 - menuEl.offsetHeight) + "px";
  (menuEl.querySelector(".on") || menuEl.querySelector("button")).focus();
  menuEl.onkeydown = (e) => {  // стрілки ходять по пунктах
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = [...menuEl.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement) + (e.key === "ArrowDown" ? 1 : -1);
    items[(i + items.length) % items.length].focus();
  };
  menuEl.querySelectorAll("button").forEach((b) => (b.onclick = () => {
    closeMenu();
    anchor.focus();
    onPick(values[Number(b.dataset.i)]);
  }));
  // клік поза меню закриває його; обробник знімається разом із меню,
  // інакше «забутий» обробник закривав би наступне меню одразу після відкриття
  setTimeout(() => document.addEventListener("click", onOutsideClick));
}
function onOutsideClick(e) {
  if (menuEl && !menuEl.contains(e.target)) closeMenu();
}
function closeMenu() {
  document.removeEventListener("click", onOutsideClick);
  if (menuEl) { menuEl.remove(); menuEl = null; }
}

// Діалог: повертає true/false. okText = null — лише кнопка «Закрити».
function confirmBox(title, text, okText = "Так", danger = false) {
  return new Promise((resolve) => {
    const ov = document.createElement("div");
    ov.className = "overlay";
    ov.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><h3 id="modalTitle">${esc(title)}</h3><p>${esc(text)}</p><div class="btns">
      <button class="cancel">${okText ? "Скасувати" : "Закрити"}</button>
      ${okText ? `<button class="ok${danger ? " danger" : ""}">${esc(okText)}</button>` : ""}</div></div>`;
    const back = document.activeElement;
    const done = (v) => { ov.remove(); document.removeEventListener("keydown", key); back?.focus(); resolve(v); };
    const key = (e) => { if (e.key === "Escape") done(false); if (e.key === "Enter" && okText) done(true); trapTab(e, ov); };
    ov.onclick = (e) => { if (e.target === ov) done(false); };
    ov.querySelector(".cancel").onclick = () => done(false);
    if (okText) ov.querySelector(".ok").onclick = () => done(true);
    document.addEventListener("keydown", key);
    document.body.appendChild(ov);
    (ov.querySelector(".ok") || ov.querySelector(".cancel")).focus();
  });
}

// Вікно з довідкою (html — вже безпечна розмітка) і кнопкою «Зрозуміло»
function infoBox(title, html) {
  const ov = document.createElement("div");
  ov.className = "overlay";
  ov.innerHTML = `<div class="modal wide" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><h3 id="modalTitle">${esc(title)}</h3><div class="body">${html}</div>
    <div class="btns"><button class="ok">Зрозуміло</button></div></div>`;
  const back = document.activeElement;
  const done = () => { ov.remove(); document.removeEventListener("keydown", key); back?.focus(); };
  const key = (e) => { if (e.key === "Escape") done(); trapTab(e, ov); };
  ov.onclick = (e) => { if (e.target === ov) done(); };
  ov.querySelector(".ok").onclick = done;
  document.addEventListener("keydown", key);
  document.body.appendChild(ov);
  ov.querySelector(".ok").focus();
}

// Tab не виходить за межі відкритого діалогу
function trapTab(e, box) {
  if (e.key !== "Tab") return;
  const items = [...box.querySelectorAll("button, a, input")];
  const first = items[0], last = items[items.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

let toastTimer;
function toast(text) {
  const t = $("toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}
