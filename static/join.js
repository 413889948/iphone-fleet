'use strict';
if (cloud) {
  const openJoin = $('#joinFleet');
  openJoin.hidden = false;
  const states = {pending:'待审核', adding:'同步待确认', approved:'待写入', active:'已登记',
    retiring:'撤销待确认', revoked:'已撤销', denied:'已拒绝', expired:'已过期'};
  const dialog = $('dialog');
  let timer = 0, busy = false, generation = 0;
  const close = () => {
    generation++;
    clearInterval(timer);
    dialog.classList.remove('joins');
    $('#joinPane')?.remove();
  };
  dialog.addEventListener('close', close);
  function row(title, detail, actions, label) {
    const el = document.createElement('div');
    el.className = 'jRow';
    const text = document.createElement('div'), bold = document.createElement('strong'),
      note = document.createElement('small'), badge = document.createElement('span');
    bold.textContent = title;
    note.textContent = detail;
    badge.textContent = label;
    text.append(bold,note);
    el.append(text,badge);
    for (const [op, title, id] of actions) {
      const b = document.createElement('button');
      b.className = op === 'approve' ? 'primary' : 'outline';
      b.textContent = title;
      b.dataset.action = op;
      b.onclick = () => {
        if ((op === 'revoke' || op === 'disable' || op === 'reject') &&
            !window.confirm('确认' + title + ' ' + id + '？')) return;
        submit({op,id});
      };
      el.append(b);
    }
    return el;
  }
  const date = t => new Date(t*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
  async function submit(data = {op:'list'}) {
    if (!$('#joinPane') || busy) return;
    busy = true;
    const view = generation;
    try {
      const res = await api('api/invitations',data);
      if (view !== generation || !$('#joinPane')) return;
      if (res.code) {
        $('#newCode').hidden = false;
        $('#joinCode').textContent = res.code;
      }
      const now = Date.now()/1000;
      $('#jRequests').replaceChildren(...res.requests.map(x => {
        const actions = [];
        if (x.state === 'pending') actions.push(['reject','拒绝',x.id],['approve','通过',x.id]);
        if (x.state === 'adding') actions.push(['approve','重试',x.id]);
        if (['approved','active','adding','retiring'].includes(x.state)) actions.push(['revoke','撤销',x.id]);
        const state = x.state === 'approved' && x.deadline <= now ? '领取过期，请撤销' : states[x.state];
        return row(x.id, x.model+' · iOS '+x.ios+' · '+date(x.created)+' · 邀请 '+x.invite.slice(-6),actions,state);
      }));
      $('#jInvites').replaceChildren(...res.invites.map(x => {
        const status = x.disabled ? '已停用' : x.expires <= now ? '已过期' : x.used >= x.quota ? '已用完' : '有效';
        return row('邀请 '+x.id.slice(-6), '已申请 '+x.used+' / '+x.quota+' 台 · '+date(x.expires)+' 到期',
          x.disabled || x.expires <= now ? [] : [['disable','停用',x.id]],status);
      }));
      if (!res.requests.length) $('#jRequests').textContent = '暂无申请。朋友提交后会自动显示在这里。';
      if (!res.invites.length) $('#jInvites').textContent = '还没有创建邀请码。';
    } catch (e) { toast(e.message); }
    finally { busy = false; }
  }
  openJoin.onclick = $('#add').onclick = () => {
    dialog.classList.add('joins');
    modal('设备接入', `<section id="joinPane">
      <div class="jRow"><div>服务器地址 <strong id="jAddress"></strong></div>
        <button id="jAddressCopy" class="outline">复制地址</button></div>
      <p>将服务器地址和邀请码私下发给朋友。邀请码只用于申请接入，不能登录或控制设备。请核对机主同意和申请编号后逐台审核。</p>
      <div class="jSettings">
        <label>可申请台数<input id="jCount" type="number" min="1" max="32" value="1"></label>
        <label>有效期<select id="jTTL"><option value="30">30 分钟</option><option value="120">2 小时</option><option value="1440">24 小时</option></select></label>
        <button id="jCreate" class="primary">生成邀请码</button>
      </div>
      <div id="newCode" hidden><code id="joinCode"></code><button id="jCopy">复制</button>
        <small>仅本次显示。每份申请占一个名额，提交后不返还。</small></div>
      <h3>注册审核 <button id="jRefresh">刷新</button></h3>
      <div id="jRequests"></div>
      <h3>邀请记录</h3><div id="jInvites"></div>
      <p>停用邀请码会拒绝待审申请。已批准设备请单独撤销。审核后请保持登录，朋友需在 30 分钟内完成写入。</p>
      </section>`);
    const address = location.hostname + ':' + (location.port || '443');
    $('#jAddress').textContent = address;
    $('#jAddressCopy').onclick = async () => {
      try { await navigator.clipboard.writeText(address); toast('服务器地址已复制'); }
      catch { toast('请选中服务器地址手动复制'); }
    };
    $('#jCreate').onclick = () => {
      const count = Number($('#jCount').value);
      if (!Number.isInteger(count) || count<1 || count>32) return toast('请填写 1 至 32 台');
      submit({op:'create',count,minutes:Number($('#jTTL').value)});
    };
    $('#jCopy').onclick = async () => {
      try { await navigator.clipboard.writeText($('#joinCode').textContent); toast('邀请码已复制'); }
      catch { toast('请选中邀请码手动复制'); }
    };
    $('#jRefresh').onclick = () => submit();
    submit();
    timer = setInterval(() => { if (!document.hidden) submit(); }, 4500);
  };
}
