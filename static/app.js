'use strict';
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const paths = {
  upload: 'M12 16V3M6.5 8.5L12 3L17.5 8.5M3 14V19Q3 21 5 21H19Q21 21 21 19V14',
  phone: 'M7 2H17Q19 2 19 4V20Q19 22 17 22H7Q5 22 5 20V4Q5 2 7 2ZM10 18H14',
  grid: 'M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z',
  clock: 'M12 3A9 9 0 1 1 11.99 3M12 7V12L16 14',
  sync: 'M20 10A8 8 0 0 0 6 6L3 9M3 4V9H8M4 14A8 8 0 0 0 18 18L21 15M21 20V15H16',
  help: 'M12 2A10 10 0 1 1 11.99 2M9 9A3 3 0 1 1 13 12Q12 12 12 14M12 17V17.2',
  search: 'M10 3A7 7 0 1 1 9.99 3M15 15L21 21',
  plus: 'M5 12H19M12 5V19',
  pause: 'M8 5V19M16 5V19',
  play: 'M6 4L20 12L6 20Z',
  expand: 'M9 4H4V9M15 4H20V9M20 15V20H15M9 20H4V15',
  cursor: 'M3 3L10 21L13 13L21 10ZM13 13L21 21',
  home: 'M3 10L12 3L21 10V20H15V14H9V20H3Z',
  up: 'M12 21V3M5 10L12 3L19 10',
  down: 'M12 3V21M5 14L12 21L19 14',
  send: 'M3 4L22 12L3 20L6 12ZM6 12H14',
  stars: 'M10 4Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 4ZM19 2V8M16 5H22',
  close: 'M6 6L18 18M18 6L6 18',
  check: 'M4 12L10 18L20 6',
  right: 'M9 6L15 12L9 18',
  exit: 'M10 3H4V21H10M9 12H21M16 7L21 12L16 17',
};
const icon = (k) =>
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
  paths[k] +
  '"/></svg>';
$$('[data-i]').forEach((i) => (i.outerHTML = icon(i.dataset.i)));
const escapeHtml = (x) =>
  String(x ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
const names = (d) => d;
const cloud = document.body.dataset.public === '1',
  nonce = $('meta[name=panel]').content;
let token = '',
  page = 'main',
  selected = '',
  ds = {},
  history = [],
  only = false,
  targets = new Set(),
  paused = false,
  wallPause = false,
  loaded = false,
  planning = false,
  planKey = '',
  start = null,
  toastTimer,
  connected = false,
  gen = 0,
  lastBoard = 0,
  fetching = false,
  ai = false;
const cache = {},
  watches = new Set(),
  next = {},
  problems = {},
  pending = new Set();
const label = {
  tap: '点击',
  home: '返回主屏幕',
  keys: '输入文字',
  launch: '打开应用',
  screen: '刷新画面',
  swipe: '滑动',
  wait: '等待毫秒',
  status: '检查状态',
};
function toast(t) {
  clearTimeout(toastTimer);
  $('#toast').textContent = t;
  $('#toast').hidden = false;
  toastTimer = setTimeout(() => ($('#toast').hidden = true), 4400);
}
const sessionKey = 'fleet.session.v1';
function sessionValue(value) {
  try {
    if (value === undefined) return sessionStorage.getItem(sessionKey) || '';
    if (value) sessionStorage.setItem(sessionKey, value);
    else sessionStorage.removeItem(sessionKey);
  } catch {
    return '';
  }
}
function lock() {
  window.fleetTransfer?.reset();
  sessionValue('');
  endStream();
  socket?.close();
  token = '';
  gen++;
  $('#login').hidden = false;
  $('#password').value = '';
  $('#live').removeAttribute('src');
  $('dialog').close();
  for (const d of Object.keys(cache)) {
    URL.revokeObjectURL(cache[d].url);
    delete cache[d];
  }
  $('#devices').replaceChildren();
  $('#history').replaceChildren();
  $('#current').replaceChildren();
  $('#wallGrid').replaceChildren();
  ds = {};
  history = [];
  $('#prompt').value = '';
  $('#typing').value = '';
  $('#body').replaceChildren();
  targets.clear();
  selected = '';
  $('#password').focus();
}
async function api(path, data = {}, blob = false) {
  const sessionAtSend = token;
  const r = await fetch('./' + path, {
    method: 'POST',
    headers: {
      'X-Panel': nonce,
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
    },
    body: JSON.stringify(data),
    cache: 'no-store',
    redirect: 'error',
    credentials: 'omit',
    signal: AbortSignal.timeout(path === 'api/plan' ? 127000 : 33000),
  });
  if (r.status === 401 && path !== 'login') {
    if (cloud && token === sessionAtSend && token) lock();
    throw Error('请重新登录');
  }
  if (r.status === 403) throw Error('服务已更新，请刷新页面');
  if (r.status === 429) throw Error('请求过于频繁，请稍后再试');
  if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || '操作未确认，请刷新画面');
  return blob ? r.blob() : r.json();
}
$('#signin').onsubmit = async (e) => {
  e.preventDefault();
  const btn = $('#signin button');
  btn.disabled = true;
  $('#reason').textContent = '';
  try {
    token = (await api('login', { key: $('#password').value.trim() })).session;
    sessionValue(token);
    $('#login').hidden = true;
    $('#password').value = '';
    await board(true);
  } catch (e) {
    $('#reason').textContent = e.message;
  } finally {
    btn.disabled = false;
  }
};
$('#logout').hidden = !cloud;
$('#logout').onclick = async () => {
  try {
    await api('logout');
  } finally {
    lock();
  }
};
function markup(el, s) {
  if (el._last !== s || !el.childElementCount) {
    el.innerHTML = s;
    el._last = s;
  }
}
function pick(d) {
  finishPointer();
  selected = d;
  targets = new Set([d]);
  start = null;
  paused = false;
  go('main');
}
function go(p) {
  endStream();
  page = p;
  for (const el of $$('main>section')) el.hidden = el.id !== p;
  for (const b of $$('nav button')) b.classList.toggle('on', b.dataset.page === p);
  $('.stage').classList.remove('large');
  render();
  pump();
}
$$('nav button').forEach((b) => (b.onclick = () => go(b.dataset.page)));
function visible(d) {
  return page === 'main' ? selected === d && !paused : page === 'wall' && !wallPause;
}
function paint() {
  const d = selected,
    v = ds[d],
    c = cache[d],
    el = $('#live'),
    busy = v?.job || pending.has(d);
  $('#phone').classList.toggle('sending', pending.has(d));
  const age = c ? Math.max(0, Math.floor((Date.now() - c.time) / 1000)) : 0;
  el.hidden = !c;
  if (!rtc && c && el.src !== c.url) {
    el.src = c.url;
    $('#phone').style.aspectRatio = c.width + '/' + c.height;
    $('#phone').style.height = 'min(100cqh, ' + (100 * c.height) / c.width + 'cqw)';
  }
  const note = !connected
    ? '云端连接中断'
    : !v
      ? '没有可用设备'
      : !v.online
        ? '设备离线'
        : v.job
          ? '任务执行中…'
          : !c
            ? problems[d] || '正在获取画面…'
            : age > 35
              ? '画面已过期，请刷新'
              : '';
  $('#wait').textContent = note;
  $('#wait').hidden = !note;
  $('#size').textContent = c ? c.width + ' × ' + c.height + ' px' : '';
  $('#age').textContent = c
    ? (paused ? '已暂停 · ' : watches.has(d) ? '刷新中 · ' : '') +
      age +
      ' 秒前更新' +
      (problems[d] ? ' · ' + problems[d] : '')
    : watches.has(d)
      ? '连接手机中'
      : '等待画面';
  $('#age').title = problems[d] || '';
  if (!rtc && c?.outdated) $('#age').textContent = paused ? '请刷新画面后继续' : '正在更新画面…';
  for (const b of $$('.controls button,.inline button,#check,#refresh'))
    b.disabled = !!busy || !v?.online || !connected;
  $('#plan').disabled = planning || !targets.size || !ai || !connected;
  if (rtc) paintStream();
  $('#state').textContent =
    rtc?.kind === 'wifi' && rtc.last
      ? 'LAN · ' + selected
      : (v?.online && v.transport === 'wss' && ready ? 'WSS · ' : '') + selected;
  for (const tile of $$('.tile')) {
    const id = tile.dataset.device,
      info = cache[id],
      image = tile.querySelector('img');
    if (info && image.src !== info.url) image.src = info.url;
    image.hidden = !info;
    tile.querySelector('.preview span').hidden = !!info;
    tile.querySelector('small').textContent = !ds[id]?.online
      ? '已离线'
      : problems[id] ||
        (info ? Math.floor((Date.now() - info.time) / 1000) + ' 秒前更新' : '正在获取画面');
  }
}
function rows(items) {
  return items
    .map(
      (j) =>
        '<div class="record"><em>' +
        escapeHtml(j.kind) +
        '</em><div><b>' +
        escapeHtml(j.title) +
        '</b><small>' +
        escapeHtml(names(j.device)) +
        ' · ' +
        new Date(j.started).toLocaleString('zh-CN', {
          month: 'numeric',
          day: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        }) +
        ' · ' +
        j.done +
        '/' +
        j.total +
        '</small><small>' +
        escapeHtml(j.result) +
        '</small></div><em class="' +
        (j.state === '未完成' ? 'bad' : '') +
        '">' +
        escapeHtml(j.state) +
        '</em>' +
        (j.state === '执行中' ? '<button data-stop="' + j.id + '" class="link">停止</button>' : '') +
        '</div>',
    )
    .join('');
}
function render() {
  window.fleetTransfer?.render();
  const ids = Object.keys(ds),
    online = ids.filter((d) => ds[d].online),
    q = $('#search').value.toLowerCase();
  $('#count').textContent = online.length + ' / ' + ids.length + ' 在线';
  $('#filter').textContent = only ? '仅看在线' : '全部设备';
  markup(
    $('#devices'),
    ids
      .filter((d) => (!only || ds[d].online) && (d + ' ' + names(d)).toLowerCase().includes(q))
      .map(
        (d) =>
          '<button class="dev ' +
          (selected === d ? 'active' : '') +
          '" data-device="' +
          d +
          '"><span class="glyph"></span><span><b>' +
          escapeHtml(names(d)) +
          '</b><small class="' +
          (ds[d].online ? 'online' : 'offline') +
          '">' +
          (ds[d].online ? (ds[d].job ? '执行中' : '在线') : '离线') +
          '</small></span>' +
          (d === selected ? icon('right') : '') +
          '</button>',
      )
      .join('') || '<p class="tip">没有匹配的设备</p>',
  );
  $('#selected').textContent = names(selected) || '设备画面';
  $('#state').textContent = selected;
  $('#connection').className = connected ? 'online' : 'offline';
  $('#connection').textContent = connected ? '云端已连接' : '连接中';
  $('#pause').innerHTML = icon(paused ? 'play' : 'pause') + (paused ? '继续监看' : '暂停画面');
  $('#wallPause').textContent = wallPause ? '继续监看' : '暂停全部';
  markup(
    $('#targets'),
    ids
      .map(
        (d) =>
          '<button data-target="' +
          d +
          '" class="' +
          (targets.has(d) ? 'chosen' : '') +
          '" ' +
          (!ds[d].online ? 'disabled' : '') +
          '>' +
          (targets.has(d) ? icon('check') : '') +
          escapeHtml(names(d)) +
          '</button>',
      )
      .join(''),
  );
  $('.tag').textContent = ai ? 'Codex' : 'Codex 离线';
  if (!planning) $('#plan').innerHTML = icon('stars') + (ai ? '生成分配计划' : '请先唤醒 Mac');
  const filter = $('#logfilter').value;
  markup(
    $('#history'),
    rows(history.filter((j) => filter === '全部任务' || j.kind === filter)) || '<p>还没有任务记录</p>',
  );
  markup($('#current'), rows(history.filter((j) => j.device === selected).slice(0, 1)));
  markup(
    $('#wallGrid'),
    ids
      .map(
        (d) =>
          '<button class="tile" data-device="' +
          d +
          '"><b class="' +
          (ds[d].online ? 'online' : 'offline') +
          '">' +
          escapeHtml(names(d)) +
          '</b><div class="preview"><img hidden alt="设备画面"><span>' +
          icon('phone') +
          '</span></div><small></small></button>',
      )
      .join(''),
  );
  paint();
}
async function board(force = false) {
  if ((cloud && !token) || fetching) return;
  const old = gen;
  fetching = true;
  try {
    const b = await api('api/board', { force });
    if (old !== gen) return;
    ds = b.devices;
    history = b.history;
    ai = b.worker;
    connected = true;
    $('#error').hidden = true;
    if (!ds[selected]) {
      selected = Object.keys(ds).find((d) => ds[d].online) || Object.keys(ds)[0] || '';
      if (selected) targets = new Set([selected]);
    }
    for (const d of [...targets]) if (!ds[d]?.online) targets.delete(d);
    for (const d of Object.keys(ds)) {
      const f = ds[d].frame;
      if (!ds[d].job && !requests.size && pending.has(d)) {
        pending.delete(d);
        next[d] = 0;
      }
      if (!rtc && f && f.id !== cache[d]?.id && visible(d) && !watches.has(d) && !ds[d].job) {
        watches.add(d);
        loadFrame(d, f, old)
          .catch(() => {})
          .finally(() => watches.delete(d));
      }
    }
    loaded = true;
    connectControl();
    render();
    chooseSource();
    pairingPrompt();
    pump();
  } catch (e) {
    if (old === gen) {
      connected = false;
      $('#error').textContent = e.message;
      $('#error').hidden = false;
      paint();
    }
  } finally {
    fetching = false;
  }
}
async function loadFrame(d, f, old) {
  const b = await api('api/frame', { device: d, id: f.id }, true);
  if (old !== gen || start?.d === d || rtc) return;
  const url = URL.createObjectURL(b);
  if (cache[d]) URL.revokeObjectURL(cache[d].url);
  cache[d] = { url, id: f.id, time: f.at * 1000, width: f.width, height: f.height };
  problems[d] = '';
  paint();
}
async function watch(d, full = false) {
  if (rtc || !d || watches.has(d) || !ds[d]?.online || ds[d]?.job || pending.has(d)) return;
  watches.add(d);
  const old = gen;
  paint();
  try {
    const f = await api('api/watch', { device: d, full });
    if (old === gen && f.id && f.id !== cache[d]?.id) await loadFrame(d, f, old);
  } catch (e) {
    problems[d] = e.message;
  } finally {
    next[d] = Date.now() + (problems[d] ? 5000 : page === 'wall' ? 3500 : 1800);
    watches.delete(d);
    paint();
  }
}
function pump() {
  if (rtc || !connected || document.hidden || (cloud && !token)) return;
  for (const d of Object.keys(ds)) {
    if (watches.size >= 5) break;
    if (visible(d) && !start && Date.now() > (next[d] || 0)) watch(d);
  }
}
async function manual(op, value = '', frame = '') {
  const d = selected;
  if (pending.has(d) || ds[d]?.job) return;
  pending.add(d);
  paint();
  try {
    if (ready) {
      const t = performance.now();
      const data = await sendControl({ device: d, op, value, frame, video: rtc?.id });
      lastAck = Math.round(performance.now() - t);
      if (op === 'keys') $('#typing').value = '';
      pending.delete(d);
      next[d] = 0;
      if (op === 'status')
        toast(
          op === 'status'
            ? 'iOS ' + data.version + ' · ' + data.width + ' × ' + data.height
            : '已执行 · ' + lastAck + ' ms',
        );
      if (!rtc && op !== 'status' && cache[d]) cache[d].outdated = true;
      paint();
      pump();
      board();
      return;
    }
    if (rtc) throw Error('请等待控制重连');
    const r = await api('api/manual', { device: d, op, value, frame });
    next[d] = 0;
    if (op === 'keys') $('#typing').value = '';
    toast(watches.has(d) ? '当前截图完成后执行' : '已提交到 ' + names(d));
    await board();
  } catch (e) {
    pending.delete(d);
    toast(e.message);
    paint();
  }
}
const live = $('#phone');
function point(e, c) {
  const box = live.getBoundingClientRect();
  return [
    Math.max(0, Math.min(c.width - 1, Math.floor(((e.clientX - box.left) * c.width) / box.width))),
    Math.max(0, Math.min(c.height - 1, Math.floor(((e.clientY - box.top) * c.height) / box.height))),
  ];
}
$('#home').onclick = () => manual('home');
$('#check').onclick = () => manual('status');
for (const k of ['up', 'down'])
  $('#' + k).onclick = () => {
    const c = drawable();
    if (!c) return toast('请等待画面更新');
    let x = Math.round(c.width * 0.48),
      a = Math.round(c.height * 0.73),
      b = Math.round(c.height * 0.28);
    manual('swipe', [x, k === 'up' ? a : b, x, k === 'up' ? b : a, 490].join(','), c.id);
  };
$('#apps').onchange = () => ($('#bundle').hidden = $('#apps').value !== 'custom');
$('#launch').onclick = () =>
  manual('launch', $('#apps').value === 'custom' ? $('#bundle').value.trim() : $('#apps').value);
$('#send').onclick = () => {
  if ($('#typing').value) manual('keys', $('#typing').value);
};
$('#refresh').onclick = () => watch(selected, true);
$('#pause').onclick = () => {
  endStream();
  paused = !paused;
  render();
  pump();
};
$('#wallPause').onclick = () => {
  wallPause = !wallPause;
  render();
  pump();
};
$('#big').onclick = () => $('.stage').classList.toggle('large');
document.onkeydown = (e) => {
  if (e.key === 'Escape') $('.stage').classList.remove('large');
};
$('#sync').onclick = () => board(true);
$('#search').oninput = render;
$('#filter').onclick = () => {
  only = !only;
  render();
};
$('#logfilter').onchange = render;
$('#all').onclick = () => {
  targets = new Set(Object.keys(ds).filter((d) => ds[d].online));
  render();
};
document.addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const { device, target, stop } = b.dataset;
  if (device) pick(device);
  if (target) {
    targets.has(target) ? targets.delete(target) : targets.add(target);
    render();
  }
  if (stop) {
    try {
      await api('api/stop', { id: stop, device: history.find((j) => j.id === stop).device });
      toast('当前步骤结束后停止');
    } catch (e) {
      toast(e.message);
    }
  }
});
function modal(title, body) {
  $('#dlgtitle').textContent = title;
  $('#body').innerHTML = body;
  $('dialog').showModal();
}
$('#close').onclick = () => $('dialog').close();
$('#guide').onclick = () =>
  modal(
    '操作指南',
    '<h3>控制与监看</h3><p>点击手机画面模拟轻触，拖动模拟滑动。自动模式优先用附近 Mac 的原生投屏。蓝牙可用时按住拖动，其他情况下先画轨迹、松手按起终点执行一次滑动。点击仍走 AScript。没有投屏时用轻量预览，点刷新可取原图。同网优先在这台 Mac 的本机控制台选择 Wi-Fi 直连，首次连接需要云端配对。公网版可选 WebRTC · AScript 转码，或通过推流设置连接 VDO.Ninja。选截图、暂停或离开控制页即停止本页观看。使用 VDO.Ninja 时请在手机另行停止广播。回执时间只统计控制响应。切到多屏监看可查看所有在线手机。</p><h3>AI 任务</h3><p>勾选目标手机并描述任务。登录的 Mac 使用 Codex 生成分步计划，确认后各台手机独立运行。计划五分钟内有效。任务记录可停止后续步骤。</p><h3>安全</h3><p>不要输入口令、验证码或账号密钥。结果不明时应先刷新。公网控制台使用完请退出登录。屏幕锁定或手机重启后请检查 AScript 激活状态。</p>',
  );
$('#add').onclick = () =>
  modal(
    '接入新设备',
    '<ol><li>在新手机激活 AScript，确认 Agent 已就绪。</li><li>在 Mac 的 Codex 中调用 $iphone-cloud，提供新设备 ID 和它的开发者地址。</li><li>在可信局域网完成首次配对，启动手机上的 CodexCloud 工程。</li><li>更新云端设备配置后重新登录，检查新手机状态。</li></ol><p>每台手机使用独立密钥，不要复制其他手机的工程。</p>',
  );
$$('.examples button').forEach((b) => (b.onclick = () => ($('#prompt').value = b.textContent)));
$('#plan').onclick = async () => {
  if (!$('#prompt').value.trim()) return $('#prompt').focus();
  planning = true;
  $('#plan').disabled = true;
  $('#plan').textContent = 'Codex 正在规划…';
  try {
    const r = await api('api/plan', { text: $('#prompt').value, targets: [...targets] });
    planKey = r.key;
    modal(
      '确认分配计划',
      '<p>' +
        escapeHtml(r.plan.note) +
        '</p>' +
        r.plan.tasks
          .map(
            (t) =>
              '<h3>' +
              escapeHtml(names(t.device)) +
              ' · ' +
              escapeHtml(t.title) +
              '</h3><ol>' +
              t.steps
                .map((s) => '<li>' + escapeHtml(label[s.op]) + ' ' + escapeHtml(s.value) + '</li>')
                .join('') +
              '</ol>',
          )
          .join('') +
        (r.plan.tasks.length
          ? '<button class="primary" id="commit">确认执行 · ' + r.plan.tasks.length + ' 台</button>'
          : ''),
    );
    if ($('#commit'))
      $('#commit').onclick = async (e) => {
        const b = e.target;
        b.disabled = true;
        try {
          await api('api/commit', { key: planKey });
          $('dialog').close();
          $('#prompt').value = '';
          await board();
          go('log');
          toast('任务已分配');
        } catch (err) {
          b.disabled = false;
          $('#dlgtitle').textContent = err.message;
        }
      };
  } catch (e) {
    toast(e.message);
  } finally {
    planning = false;
    render();
  }
};
$('#where').textContent = cloud ? '记录在云端，不保存截图' : '保存在这台 Mac 上';
let socket = null,
  ready = false,
  seq = 0,
  rtc = null,
  lastAck = 0;
const requests = new Map(),
  video = $('#rtc'),
  source = $('#source');
function connectControl() {
  if (socket || (cloud && !token)) return;
  const url = new URL('./control', location.href);
  url.protocol = cloud ? 'wss:' : 'ws:';
  const ws = (socket = new WebSocket(url));
  ws.onopen = () => ws.send(JSON.stringify({ session: token, nonce }));
  ws.onmessage = (e) => {
    if (e.data instanceof Blob) {
      if (rtc?.kind === 'wifi') showLAN(rtc, e.data);
      return;
    }
    const r = JSON.parse(e.data);
    if (r.ended) {
      if (rtc?.id === r.ended) endStream('Wi-Fi 直连中断');
      return;
    }
    if (r.ready) {
      ready = true;
      return;
    }
    const q = requests.get(r.id);
    if (!q) return;
    requests.delete(r.id);
    clearTimeout(q.timer);
    if (r.error) q.reject(Error(r.error));
    else q.resolve(r.data);
  };
  ws.onclose = () => {
    if (socket !== ws) return;
    ready = false;
    socket = null;
    if (rtc?.kind === 'wifi') endStream('本机连接中断');
    for (const q of requests.values()) {
      clearTimeout(q.timer);
      q.reject(Error('回执中断，请核对画面后操作'));
    }
    requests.clear();
  };
}
function sendControl(data) {
  return new Promise((resolve, reject) => {
    if (!ready || socket?.readyState !== 1) return reject(Error('控制连接未就绪'));
    const id = ++seq;
    const timer = setTimeout(() => {
      requests.delete(id);
      reject(Error('未收到回执，请核对画面'));
    }, 25000);
    requests.set(id, { resolve, reject, timer });
    socket.send(JSON.stringify({ ...data, id }));
  });
}
function drawable() {
  if (!rtc)
    return cache[selected]?.outdated || Date.now() - cache[selected]?.time > 35000
      ? null
      : cache[selected];
  if (
    !rtc.id ||
    !rtc.last ||
    performance.now() - rtc.last > 1600 ||
    !ready ||
    !connected ||
    ds[selected]?.job ||
    paused
  )
    return null;
  if (['native', 'wifi'].includes(rtc.kind)) return rtc;
  if (Math.abs(video.videoWidth / video.videoHeight / (rtc.width / rtc.height) - 1) > 0.035) return null;
  return rtc;
}
function paintStream() {
  const a = rtc;
  if (!a) return;
  const local = ['native', 'wifi'].includes(a.kind);
  $('#live').hidden = true;
  video.hidden = local || !a.last;
  lanCanvas.hidden = !local || !a.last;
  $('#wait').hidden = !!drawable();
  $('#wait').textContent = !a.last
    ? a.kind === 'native'
      ? '正在接收 AirPlay…'
      : local
        ? '正在建立 Wi-Fi 直连…'
        : '正在连接 WebRTC…'
    : !ready
      ? '控制通道重连中'
      : ds[selected]?.job
        ? '任务执行中'
        : '画面停顿或比例变化，已暂停触控';
  $('#age').textContent = a.last
    ? (a.kind === 'native'
        ? a.hid
          ? 'AirPlay · 蓝牙拖动 · '
          : 'AirPlay · 松手执行 · '
        : local
          ? 'Wi-Fi 直连 · '
          : 'WebRTC · ') +
      a.fps +
      ' fps' +
      (lastAck ? ' · 回执 ' + lastAck + ' ms' : '')
    : '正在等待视频…';
  $('#size').textContent = a.last
    ? local
      ? lanCanvas.width + ' × ' + lanCanvas.height
      : video.videoWidth + ' × ' + video.videoHeight
    : '';
  $('#refresh').disabled = true;
}
function endStream(reason) {
  live.onpointercancel?.({ pointerId: start?.pointer });
  const a = rtc;
  if (!a) return;
  rtc = null;
  start = null;
  source.value = source.value === 'auto' ? 'auto' : 'still';
  a.ws?.close();
  if (a.decoder?.state === 'configured') a.decoder.close();
  clearInterval(a.timer);
  a.pc?.close();
  lanCanvas.hidden = true;
  lanCanvas.width = 1;
  video.srcObject = null;
  video.hidden = true;
  $('#touch').classList.remove('show');
  if (a.kind === 'wifi' && ready) sendControl({ device: a.d, op: 'close-wifi' }).catch(() => {});
  if (a.id && a.post && a.kind !== 'wifi') a.post('stop', { id: a.id }).catch(() => {});
  if (a.channel) a.post('closefeed', { channel: a.channel }).catch(() => {});
  next[a.d] = 0;
  if (cache[a.d]) {
    URL.revokeObjectURL(cache[a.d].url);
    delete cache[a.d];
  }
  paint();
  if (reason) toast(reason + '，已切回截图');
}
const waitFor = (ms) => new Promise((r) => setTimeout(r, ms));
const lanCanvas = $('#lan');
async function showLAN(a, blob) {
  if (a.painting || !a.id) return;
  a.painting = true;
  try {
    const frame = await createImageBitmap(blob);
    if (rtc !== a) {
      frame.close();
      return;
    }
    if (!a.last) {
      lanCanvas.width = frame.width;
      lanCanvas.height = frame.height;
      $('#phone').style.aspectRatio = a.width + '/' + a.height;
      $('#phone').style.height = 'min(100cqh, ' + (100 * a.height) / a.width + 'cqw)';
    }
    if (Math.abs(frame.width / frame.height / (a.width / a.height) - 1) > 0.035) {
      frame.close();
      endStream('屏幕方向变化');
      return;
    }
    lanCanvas.getContext('2d').drawImage(frame, 0, 0);
    frame.close();
    const now = performance.now(),
      first = !a.last;
    a.last = now;
    a.count++;
    if (now - a.stamp > 1000) {
      a.fps = Math.round((a.count * 1000) / (now - a.stamp));
      a.count = 0;
      a.stamp = now;
    }
    if (first || !$('#wait').hidden) paintStream();
  } finally {
    a.painting = false;
  }
}
async function openStream(kind) {
  endStream();
  if (kind === 'still') {
    pump();
    return;
  }
  if (
    !ready ||
    !ds[selected]?.online ||
    ds[selected].job ||
    (kind !== 'whip' && ds[selected]?.transport !== 'wss')
  ) {
    source.value = 'still';
    return toast('请等待设备与控制通道就绪');
  }
  paused = false;
  source.value = kind;
  lastAck = 0;
  const d = selected,
    pc = kind === 'wifi' ? null : new RTCPeerConnection({ iceServers: [] });
  const post = (action, extra = {}) => api('api/video', { device: d, action, ...extra });
  const a = (rtc = { d, kind, pc, post, last: 0, fps: 0, count: 0, stamp: performance.now() });
  render();
  try {
    while (watches.has(d) && rtc === a) await waitFor(60);
    if (rtc !== a) return;
    if (kind === 'wifi') {
      const state = await sendControl({ device: d, op: 'wifi' });
      if (rtc !== a) return;
      Object.assign(a, state, { stamp: performance.now() });
      a.timer = setInterval(() => {
        if (rtc === a && performance.now() - (a.last || a.stamp) > 4300) endStream('手机未更新画面');
      }, 1000);
      return;
    }
    const info = await sendControl({ device: d, op: 'status' });
    if (info.locked) throw Error('请先解锁手机');
    if (rtc !== a) return;
    a.width = info.width;
    a.height = info.height;
    pc.ontrack = (e) => {
      if (rtc !== a) return;
      if ('playoutDelayHint' in e.receiver) e.receiver.playoutDelayHint = 0;
      if ('jitterBufferTarget' in e.receiver) e.receiver.jitterBufferTarget = 0;
      video.srcObject = new MediaStream([e.track]);
      video.play().catch(() => {});
      function frame(t) {
        if (rtc !== a) return;
        if (!a.last) {
          $('#phone').style.aspectRatio = a.width + '/' + a.height;
          $('#phone').style.height = 'min(100cqh, ' + (100 * a.height) / a.width + 'cqw)';
        }
        a.last = t;
        a.count++;
        if (t - a.stamp > 1000) {
          a.fps = Math.round((1000 * a.count) / (t - a.stamp));
          a.count = 0;
          a.stamp = t;
        }
        if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(frame);
      }
      if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(frame);
      else video.ontimeupdate = () => frame(performance.now());
    };
    pc.addTransceiver('video', { direction: 'recvonly' });
    await pc.setLocalDescription(await pc.createOffer());
    for (let i = 0; i < 35 && pc.iceGatheringState !== 'complete'; i++) await waitFor(60);
    if (rtc !== a) return;
    if (kind === 'bridge') {
      a.channel = (await post('start')).channel;
      if (rtc !== a) {
        await post('closefeed', { channel: a.channel });
        return;
      }
    }
    a.timer = setInterval(async () => {
      if (rtc !== a) return;
      if (a.last && performance.now() - a.last > 6000) return endStream('画面停止更新');
      if (a.channel)
        try {
          await post('keep', { channel: a.channel });
        } catch (e) {
          if (rtc === a) endStream(e.message);
        }
    }, 4000);
    let answer;
    for (let i = 0; i < 2; i++) {
      if (a.channel) await waitFor(500);
      if (rtc !== a) return;
      try {
        answer = await post(a.channel ? 'join' : 'read', {
          channel: a.channel,
          sdp: pc.localDescription.sdp,
        });
        break;
      } catch (e) {
        if (!a.channel || i >= 1 || !e.message.includes('未收到推流')) throw e;
      }
    }
    if (rtc !== a) {
      await post('stop', { id: answer.id });
      return;
    }
    a.id = answer.id;
    await pc.setRemoteDescription({ type: 'answer', sdp: answer.sdp });
    for (let i = 0; i < 120 && rtc === a && !a.last; i++) await waitFor(100);
    if (!a.last && rtc === a) throw Error('未收到视频帧，请检查媒体端口');
  } catch (e) {
    if (rtc === a) endStream(e.message);
  }
}

$('#whip').onclick = () => {
  const d = selected;
  modal(
    '手机推流 · ' + escapeHtml(names(d)),
    '<p>在 VDO.Ninja 选择 Screen Share，使用下方生成的 WHIP 地址，在手机上确认屏幕广播。然后在画面菜单选择 VDO.Ninja。请关闭麦克风，避免展示密码或通知。</p><p>推流地址只给这台手机使用，有效期 8 小时。生成新地址会停止已有广播连接，退出管理台不会停止手机广播。</p><button class="outline" id="issue">生成并复制地址</button> <button class="outline" id="revoke">停用地址</button><p id="issueNote"></p>',
  );
  for (const k of ['issue', 'revoke'])
    $('#' + k).onclick = async () => {
      try {
        const r = await api('api/video', { device: d, action: k === 'issue' ? 'generate' : 'revoke' });
        if (r.url) await navigator.clipboard.writeText(r.url);
        $('#issueNote').textContent = r.url
          ? '已复制，请粘贴到手机 WHIP 设置。'
          : '连接已停止，地址已失效。';
      } catch (e) {
        toast(e.message);
      }
    };
};
$('#streambar').hidden = false;
if (cloud) {
  const link = document.createElement('a');
  link.href = 'http://127.0.0.1:17461/';
  link.textContent = '本机 Wi-Fi ↗';
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.title = '在已配置的 Mac 上打开本机控制台，选择 Wi-Fi 直连';
  $('#streambar').insertBefore(link, $('#whip'));
}
if (!cloud) {
  source.replaceChildren(new Option('截图', 'still'), new Option('Wi-Fi 直连', 'wifi'));
  $('#whip').hidden = true;
  const link = document.createElement('a');
  link.href = '%%ORIGIN%%/fleet/';
  link.textContent = '公网视频 ↗';
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  $('#streambar').append(link);
}
window.addEventListener('pagehide', () => endStream());
setInterval(() => {
  if (!document.hidden && connected && (!cloud || token)) connectControl();
}, 1500);

if (cloud) token = sessionValue();
window.addEventListener('DOMContentLoaded', () => {
  if (cloud && !token) lock();
  else board();
});
setInterval(() => {
  if (!document.hidden) board();
}, 2200);
setInterval(() => {
  if (loaded && !document.hidden && (!cloud || token)) {
    paint();
    pump();
  }
}, 800);
document.onvisibilitychange = () => {
  if (!document.hidden) board();
  else endStream();
};
