'use strict';
const trace = $('#trail polyline'),
  marker = $('#touch');
function finishPointer(cancel = true) {
  const s = start;
  start = null;
  if (!s) return;
  clearInterval(s.tick);
  clearTimeout(s.end);
  if (cancel && s.hid) s.hid('cancel', s.p);
  trace.setAttribute('points', '');
  marker.classList.remove('show');
  if (live.hasPointerCapture(s.pointer)) live.releasePointerCapture(s.pointer);
}
function drawTrail(e) {
  const s = start,
    rect = live.getBoundingClientRect();
  const p = point(e, s.view),
    x = (p[0] * rect.width) / s.view.width,
    y = (p[1] * rect.height) / s.view.height;
  marker.style.left = x + 'px';
  marker.style.top = y + 'px';
  if (!s.last || Math.hypot(x - s.last[0], y - s.last[1]) >= 1) {
    s.last = [x, y];
    s.path.push(x.toFixed(1) + ',' + y.toFixed(1));
    if (s.path.length > 700) s.path = s.path.filter((_, i) => i % 2 === 0);
    trace.setAttribute('points', s.path.join(' '));
  }
  if (Math.hypot(s.p[0] - p[0], s.p[1] - p[1]) >= 22) s.moved = true;
  return p;
}
live.onpointerdown = (e) => {
  if (pending.has(selected)) {
    toast('等待上次回执');
    return;
  }
  const c = drawable();
  if (paused || e.button || !e.isPrimary || !c || start || !$('#wait').hidden || ds[selected]?.job)
    return;
  e.preventDefault();
  live.setPointerCapture(e.pointerId);
  start = {
    p: point(e, c),
    at: Date.now(),
    id: c.id,
    d: selected,
    pointer: e.pointerId,
    view: c,
    path: [],
  };
  drawTrail(e);
  marker.classList.add('show');
};
live.onpointermove = (e) => {
  const s = start;
  if (!s || s.pointer !== e.pointerId) return;
  const p = drawTrail(e);
  if (rtc?.kind !== 'native' || !rtc.hid || !s.moved) return;
  if (!s.hid) {
    const a = rtc;
    s.hid = (op, pt) => {
      if (a.ws.readyState === 1) a.ws.send(JSON.stringify({ op, x: pt[0], y: pt[1] }));
    };
    s.hid('down', s.p);
    s.nextPoint = p;
    s.tick = setInterval(() => {
      if (!drawable()) return finishPointer();
      if (s.nextPoint) {
        s.hid('move', s.nextPoint);
        s.nextPoint = null;
      } else if (Date.now() - s.beat > 180) {
        s.hid('hold', s.p);
        s.beat = Date.now();
      }
    }, 32);
    s.beat = Date.now();
    s.end = setTimeout(() => {
      finishPointer();
      toast('长拖已安全松开');
    }, 4800);
  } else s.nextPoint = p;
};
live.onpointercancel = live.onlostpointercapture = (e) => {
  if (start?.pointer === e.pointerId) finishPointer();
};
window.addEventListener('blur', () => finishPointer());
live.onpointerup = (e) => {
  const s = start;
  if (!s || s.pointer !== e.pointerId) return;
  const p = drawTrail(e),
    [x, y] = s.p;
  if (s.d !== selected || s.id !== drawable()?.id || ds[selected]?.job) {
    finishPointer();
    return toast('画面已变化，请重新确认');
  }
  finishPointer(false);
  if (s.hid) {
    s.hid('up', p);
    return;
  }
  if (!s.moved) manual('tap', s.p.join(','), s.id);
  else if (Math.hypot(p[0] - x, p[1] - y) >= 22)
    manual('swipe', [x, y, ...p, Math.min(2000, Math.max(200, Date.now() - s.at))].join(','), s.id);
  else toast('已回到原点，取消滑动');
};
