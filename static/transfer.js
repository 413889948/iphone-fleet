'use strict';
window.fleetTransfer = (() => {
  const CHUNK = 256 * 1024,
    LIMIT = 256 * 1024 * 1024;
  const results = $('#txResults'),
    text = $('#txText'),
    send = $('#txSend'),
    input = $('#txFiles'),
    drop = $('#txDrop');
  const album = $('#txAlbum'),
    summary = $('#txSummary'),
    stop = $('#txStop');
  let files = [],
    chosen = new Set(),
    active = null,
    initialized = false;
  const size = (n) =>
    n < 1024
      ? n + ' B'
      : n < 1048576
        ? (n / 1024).toFixed(1) + ' KiB'
        : (n / 1048576).toFixed(1) + ' MiB';
  const textBytes = () => new TextEncoder().encode(text.value).length;
  const kind = (f) =>
    !album.checked
      ? 'file'
      : /\.(jpe?g|png|gif|heic|heif|webp)$/i.test(f.name)
        ? 'image'
        : /\.(mp4|mov|m4v)$/i.test(f.name)
          ? 'video'
          : 'file';
  const locationOf = { image: '相册 · 图片', video: '相册 · 视频', file: '文件', text: '剪贴板' };
  const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
  const dest = () => [...chosen].filter((d) => ds[d]?.online && !ds[d].job);
  const count = () => files.length + Number(!!text.value);
  function sync() {
    const total = count(),
      n = dest().length;
    send.disabled =
      !!active || !n || n !== chosen.size || !total || total > 32 || textBytes() > CHUNK || !connected;
    send.textContent = active ? '传输中…' : '发送到 ' + n + ' 台';
    $('#txCount').textContent = '已选 ' + n + ' 台';
    $('#txBytes').textContent =
      total + ' 项 · ' + size(files.reduce((s, x) => s + x.size, 0) + textBytes());
    stop.hidden = !active;
    for (const el of $$('#txAll,#txClear,#txDrop,#txAlbum,#txText,#txItems button,#txFiles'))
      el.disabled = !!active;
  }
  function render() {
    if (page !== 'transfer') return;
    if (!initialized && selected) {
      if (ds[selected]?.online) chosen.add(selected);
      initialized = true;
    }
    const devices = Object.keys(ds);
    markup(
      $('#txDevices'),
      devices
        .map(
          (d) =>
            '<label><input type="checkbox" data-tx="' +
            escapeHtml(d) +
            '"' +
            (chosen.has(d) ? ' checked' : '') +
            (active || (!chosen.has(d) && (!ds[d].online || ds[d].job)) ? ' disabled' : '') +
            '>' +
            escapeHtml(names(d)) +
            (ds[d].job ? ' · 忙碌' : ds[d].online ? '' : ' · 离线') +
            '</label>',
        )
        .join('') || '暂无设备',
    );
    for (const el of $$('#txDevices input')) el.checked = chosen.has(el.dataset.tx);
    sync();
  }
  function items() {
    $('#txItems').innerHTML = files
      .map(
        (f, i) =>
          '<div><span>' +
          escapeHtml(f.name) +
          '</span><small>' +
          locationOf[kind(f)] +
          ' · ' +
          size(f.size) +
          '</small><button data-remove="' +
          i +
          '" aria-label="移除文件">×</button></div>',
      )
      .join('');
    sync();
  }
  function reset() {
    if (active) active.stop = true;
    active = null;
    initialized = false;
    chosen.clear();
    files = [];
    text.value = '';
    input.value = '';
    album.checked = true;
    results.replaceChildren();
    $('#txDevices').replaceChildren();
    summary.textContent = '等待传输';
    items();
  }
  function append(list) {
    if (active) return;
    const errors = new Set();
    for (const f of list) {
      if (
        !f.size ||
        f.size > LIMIT ||
        new TextEncoder().encode(f.name).length > 180 ||
        /^[.]|[\\/:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(f.name)
      ) {
        errors.add('已跳过空文件、超限或不支持的文件名');
        continue;
      }
      if (files.some((x) => x.name === f.name && x.lastModified === f.lastModified && x.size === f.size))
        continue;
      if (count() >= 32) {
        errors.add('最多 32 项');
        break;
      }
      files.push(f);
    }
    input.value = '';
    items();
    if (errors.size) toast([...errors].join(' · '));
  }
  $('#txDevices').onchange = (e) => {
    const d = e.target.dataset.tx;
    if (!d) return;
    if (e.target.checked) chosen.add(d);
    else chosen.delete(d);
    render();
  };
  $('#txAll').onclick = () => {
    const online = Object.keys(ds).filter((d) => ds[d].online && !ds[d].job);
    chosen = new Set(online.every((d) => chosen.has(d)) ? [] : online);
    render();
  };
  $('#txClear').onclick = () => {
    files = [];
    text.value = '';
    items();
  };
  $('#txItems').onclick = (e) => {
    if (e.target.dataset.remove !== undefined) {
      files.splice(Number(e.target.dataset.remove), 1);
      items();
    }
  };
  input.onchange = () => append(input.files);
  drop.onclick = () => input.click();
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add('over');
  };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove('over');
    append(e.dataTransfer.files);
  };
  text.oninput = () => {
    sync();
    if (textBytes() > CHUNK || count() > 32) toast('文字最多 256 KiB，连同文件最多 32 项');
  };
  album.onchange = items;
  stop.onclick = () => {
    if (active) {
      active.stop = true;
      stop.disabled = true;
      summary.textContent = '等待当前分块结束…';
    }
  };
  function row(d, item) {
    const box = document.createElement('div');
    box.className = 'txResult';
    box.innerHTML = '<b></b><small></small><progress max="100" value="0"></progress>';
    box.querySelector('b').textContent =
      names(d) + ' · ' + (item.kind === 'text' ? '剪贴板文字' : item.file.name);
    results.append(box);
    return (s, n, mode = '') => {
      box.className = 'txResult ' + mode;
      box.querySelector('small').textContent = s;
      box.querySelector('progress').value = n;
    };
  }
  async function transfer(d, item, job) {
    const id = hex(crypto.getRandomValues(new Uint8Array(16)));
    const show = row(d, item),
      file = item.file,
      kind = item.kind;
    const post = (args) => api('transfer', { device: d, op: 'transfer', args });
    let pos = 0;
    show('准备发送 · ' + locationOf[kind], 0);
    try {
      while (pos < file.size) {
        const buf = await file.slice(pos, pos + CHUNK).arrayBuffer();
        const digest = hex(await crypto.subtle.digest('SHA-256', buf));
        if (job.stop || active !== job) throw Error('已停止');
        let raw = '';
        for (let i = 0; i < buf.byteLength; i += 16384)
          raw += String.fromCharCode(...new Uint8Array(buf, i, Math.min(16384, buf.byteLength - i)));
        const reply = await post({
          id,
          kind,
          name: file.name,
          size: file.size,
          offset: pos,
          data: btoa(raw),
          digest,
        });
        pos += buf.byteLength;
        const msg = {
          photo_permission: '请在手机允许添加照片，再单独重试',
          photo_rejected: '相册未接受此格式，可改存文件',
          no_space: '手机可用空间不足',
          locked: '手机已锁定',
          clipboard_unconfirmed: '剪贴板未确认',
          file_exists: '文件名冲突',
        };
        if (msg[reply.state]) throw Error(msg[reply.state]);
        if (reply.offset !== pos) throw Error('回执不一致，请核对手机');
        if (pos < file.size) {
          if (reply.state !== 'receiving') throw Error('分块未确认');
          const n = Math.floor((100 * pos) / file.size);
          show('已校验 ' + n + '%', n);
        } else {
          if (
            reply.state !== { image: 'photos', video: 'photos', file: 'files', text: 'clipboard' }[kind]
          )
            throw Error('落地未确认，请检查手机');
          show(
            { photos: '已存入相册', files: '已保存 · ' + reply.name, clipboard: '已写入剪贴板' }[
              reply.state
            ],
            100,
            'ok',
          );
          return true;
        }
      }
    } catch (e) {
      show(e.message, 0, 'bad');
      if (active === job && pos > 0 && pos < file.size) await post({ id, cancel: true }).catch(() => {});
      return false;
    }
  }
  send.onclick = async () => {
    const devices = dest(),
      list = files.map((f) => ({ file: f, kind: kind(f) }));
    if (text.value) list.push({ file: new File([text.value], 'text.txt'), kind: 'text' });
    if (active || !devices.length || send.disabled) return;
    if (
      !confirm(
        '将 ' +
          list.length +
          ' 项发送到 ' +
          devices.join('、') +
          '？' +
          (text.value ? ' 每台手机的剪贴板内容将被替换。' : ''),
      )
    )
      return;
    const job = (active = { stop: false }),
      total = devices.length * list.length;
    let done = 0,
      ok = 0;
    results.replaceChildren();
    stop.disabled = false;
    render();
    const stats = () => {
      summary.textContent = '已完成 ' + ok + ' / ' + total + '　未确认或失败 ' + (done - ok);
    };
    stats();
    async function worker() {
      while (devices.length && !job.stop) {
        const d = devices.shift();
        for (const item of list) {
          if (job.stop) break;
          const success = await transfer(d, item, job);
          if (job !== active) return;
          done++;
          ok += Number(success);
          stats();
        }
      }
    }
    await Promise.all([worker(), worker(), worker()]);
    if (job !== active) return;
    active = null;
    if (job.stop) summary.textContent += '　已停止';
    if (ok === total) {
      files = [];
      text.value = '';
      items();
    }
    render();
    sync();
  };
  return { render, reset };
})();
