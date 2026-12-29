'use strict';
source.prepend(new Option('自动 · 优先原生', 'auto'), new Option('原生 · AirPlay', 'native'));
source.querySelector('[value=still]').textContent = 'AScript · 截图';
source.value = 'auto';
let sourceDevice = '',
  retryNative = 0;
function chooseSource() {
  if (!selected || start || paused || document.hidden || page !== 'main' || pending.has(selected))
    return;
  if (sourceDevice !== selected) {
    sourceDevice = selected;
    retryNative = 0;
    try {
      source.value = localStorage.getItem('fleet.source.' + selected) || 'auto';
    } catch {
      source.value = 'auto';
    }
    if (!source.value) source.value = 'auto';
  }
  const v = ds[selected];
  const can = ready && v?.online && v.native?.video && window.VideoDecoder;
  source.options[0].textContent = rtc?.kind === 'native' ? '自动 · 原生' : '自动 · AScript';
  if (!['auto', 'native'].includes(source.value)) return;
  if (rtc?.kind === 'native' && !can) {
    endStream('原生投屏不可用');
    return;
  }
  if (!rtc && !can && source.value === 'native' && ready) {
    source.value = 'still';
    toast('原生投屏暂不可用，已切回 AScript');
  }
  if (!rtc && can && !v.job && performance.now() > retryNative) openNative();
}
source.onchange = () => {
  const kind = source.value;
  finishPointer();
  endStream();
  source.value = kind;
  paused = false;
  retryNative = 0;
  try {
    localStorage.setItem(
      'fleet.source.' + selected,
      ['native', 'auto', 'still'].includes(kind) ? kind : 'still',
    );
  } catch {}
  if (kind === 'auto' || kind === 'native') {
    chooseSource();
    if (kind === 'native' && !rtc) {
      source.value = 'still';
      toast(
        window.VideoDecoder
          ? '请在附近 Mac 启动原生接收器并选择 Fleet Air，暂用 AScript'
          : '浏览器不支持 H.264 解码，暂用 AScript',
      );
    }
    pump();
  } else openStream(kind);
};
function openNative() {
  const url = new URL('./native', location.href);
  url.protocol = cloud ? 'wss:' : 'ws:';
  const ws = new WebSocket(url);
  ws.binaryType = 'arraybuffer';
  const a = (rtc = {
    ws,
    d: selected,
    kind: 'native',
    width: 1125,
    height: 2436,
    last: 0,
    fps: 0,
    count: 0,
    stamp: performance.now(),
    pulse: performance.now(),
  });
  const fail = () => {
    if (rtc === a) {
      retryNative = performance.now() + 12000;
      endStream('原生连接中断');
      pump();
    }
  };
  ws.onopen = () => ws.send(JSON.stringify({ nonce, session: token, device: a.d }));
  ws.onclose = fail;
  ws.onmessage = (e) => {
    if (a !== rtc) return;
    if (typeof e.data === 'string') {
      const info = JSON.parse(e.data);
      if (info.error || info.abort) {
        finishPointer();
        toast(info.error || '蓝牙拖动已中断，请核对手机');
        return;
      }
      if (!info.video) return fail();
      if (a.hid && !info.hid) finishPointer();
      if (info.id) a.id = info.id;
      a.hid = info.hid;
      a.pulse = performance.now();
      return;
    }
    try {
      const data = new Uint8Array(e.data),
        key = data[0] === 1;
      if (!a.decoder) {
        if (!key) return;
        a.decoder = new VideoDecoder({
          output: (f) => {
            try {
              if (rtc !== a) return;
              const now = performance.now();
              if (!a.last) {
                lanCanvas.width = f.displayWidth;
                lanCanvas.height = f.displayHeight;
                live.style.aspectRatio = a.width + '/' + a.height;
                live.style.height = 'min(100cqh, ' + (100 * a.height) / a.width + 'cqw)';
              }
              lanCanvas.getContext('2d').drawImage(f, 0, 0);
              a.last = now;
              a.count++;
            } finally {
              f.close();
            }
          },
          error: fail,
        });
        a.decoder.configure({ codec: 'avc1.42C01F', optimizeForLatency: true });
      }
      if (a.decoder.decodeQueueSize > 5) {
        a.skip = true;
      }
      if (a.skip && !key) return;
      a.skip = false;
      a.decoder.decode(
        new EncodedVideoChunk({
          type: key ? 'key' : 'delta',
          timestamp: Math.round(performance.now() * 1000),
          data: data.subarray(1),
        }),
      );
    } catch {
      fail();
    }
  };
  a.timer = setInterval(() => {
    if (rtc !== a) return;
    const t = performance.now();
    if (t - a.pulse > 3400 || t - (a.last || a.pulseStart) > 4200) return fail();
    if (t - a.stamp >= 1000) {
      a.fps = Math.round((1000 * a.count) / (t - a.stamp));
      a.count = 0;
      a.stamp = t;
      if (ws.readyState === 1) ws.send('{"op":"ping"}');
    }
    paintStream();
  }, 250);
  a.pulseStart = performance.now();
  paint();
}
