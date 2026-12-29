'use strict';
const pairParams = new URLSearchParams(location.hash.slice(1));
let pairingId = pairParams.get('pair'),
  pairDevice = pairParams.get('device');
if (pairingId) window.history.replaceState(null, '', location.pathname);
function pairingPrompt() {
  if (!cloud || !pairingId || !token || !ds[pairDevice] || !/^[a-f0-9]{64}$/.test(pairingId)) return;
  const id = pairingId,
    device = pairDevice;
  pairingId = '';
  modal(
    '授权本地 AI',
    '<p>仅在你刚刚发起连接、并且终端编号完全一致时确认。授权后，这台电脑能查看和操作 ' +
      escapeHtml(device) +
      '，有效期 30 天。退出网页登录不会撤销它。</p><h3>请求编号　' +
      id.slice(0, 12) +
      '</h3><button id="allowClient" class="primary">确认授权此设备</button>',
  );
  $('#allowClient').onclick = async () => {
    $('#allowClient').disabled = true;
    try {
      await api('api/clients', { op: 'allow', id, device });
      $('dialog').close();
      toast('等待本地连接，3 分钟内有效');
    } catch (e) {
      toast(e.message);
    }
  };
}
async function showClients() {
  const area = $('#grants');
  if (!area) return;
  try {
    const res = await api('api/clients');
    area.replaceChildren();
    for (const c of res.clients) {
      const item = document.createElement('div'),
        btn = document.createElement('button');
      item.className = 'row';
      item.append(
        document.createTextNode(
          c.device +
            ' · ' +
            c.id.slice(0, 12) +
            (c.waiting
              ? ' · 等待连接'
              : ' · ' + new Date(c.expires * 1000).toLocaleDateString() + ' 到期'),
        ),
      );
      btn.className = 'link';
      btn.textContent = '撤销';
      btn.onclick = async () => {
        if (!confirm('撤销这台电脑对此手机的访问？')) return;
        try {
          await api('api/clients', { op: 'remove', id: c.id });
          showClients();
        } catch (e) {
          toast(e.message);
        }
      };
      item.append(btn);
      area.append(item);
    }
    if (!res.clients.length) area.textContent = '暂无授权';
  } catch (e) {
    area.textContent = e.message;
  }
}
$('#connectAI').onclick = () => {
  const url = cloud ? location.origin + '/fleet/' : $('#streambar a').href;
  const repo = '%%REPOSITORY%%';
  if (!repo || repo.includes('/OWNER/')) return toast('请在 site.json 中设置公开仓库地址并重启面板');
  const device = selected;
  if (!/^[a-z0-9_-]{1,48}$/.test(device)) return toast('请先选择手机');
  const pre =
    '请在本机接入 Fleet。公开仓库 ' +
    repo +
    '，先检查已有项目和配置。若尚未克隆，运行 git clone ' +
    repo +
    '.git，进入仓库，查看 README.md 和 connect.py。用 Python 3.10+，不要覆盖现有配置，不要在聊天中索取密码或密钥。';
  const cmd = 'python3 connect.py --url ' + url + ' --device ' + device;
  const texts = [
    pre +
      '使用 MCP stdio（CLI 只负责安装）。Codex 运行 ' +
      cmd +
      ' --codex --skill 。其他客户端运行 ' +
      cmd +
      ' 并按输出配置 mcpServers。请把终端的请求编号告诉我，让我在打开的网页核对后亲自授权。连接后只用 iphone_list 和 iphone_status 验证 ' +
      device +
      '，不要操作其他手机。',
    pre +
      '只安装 Codex Skill，执行 python3 connect.py --skill 。检查 ~/.codex/skills/iphone-fleet/SKILL.md 或 CODEX_HOME 对应目录，说明新会话加载方式。此步骤不授权设备。',
  ];
  modal(
    '接入本地 AI',
    '<div class="connectInfo"><small>当前设备　' +
      escapeHtml(device) +
      '</small><h3>通过 MCP 连接</h3><p>复制给本地 AI。Codex 会同时安装 Skill，其他客户端使用生成的 stdio 配置。公开安装，机主在浏览器单独授权。</p><button class="primary" id="copyMcp">复制 MCP 接入指令</button> <button class="link" id="copySkill">只复制 Skill 安装指令</button><details><summary>查看指令和安装步骤</summary><textarea id="copyText" readonly></textarea><a href="' +
      repo +
      '#readme" target="_blank" rel="noopener noreferrer">GitHub 部署与使用说明 ↗</a></details><small>复制内容不含密钥。CLI 只负责安装，MCP 通过云端 AScript 控制手机。</small>' +
      (cloud
        ? '<h3>已授权的电脑</h3><div id="grants">正在获取…</div><button id="refreshClients" class="link">刷新授权</button>'
        : '<a href="' + url + '" target="_blank" rel="noopener noreferrer">去公网管理授权 ↗</a>') +
      '</div>',
  );
  const field = $('#copyText');
  field.value = texts[0];
  ['#copyMcp', '#copySkill'].forEach(
    (id, i) =>
      ($(id).onclick = async () => {
        field.value = texts[i];
        try {
          await navigator.clipboard.writeText(field.value);
          $(id).textContent = '已复制，粘贴给 AI';
        } catch {
          field.parentElement.open = true;
          field.select();
          $(id).textContent = '请手动复制选中文字';
        }
      }),
  );
  if (cloud) {
    $('#refreshClients').onclick = showClients;
    showClients();
  }
};
