import asyncio, os, json, re, shutil
from pathlib import Path
from client import config

ROOT = Path(__file__).resolve().parent
PRIVATE = Path(os.getenv("STATE_DIRECTORY") or (Path.home() / ".config/iphone-cloud"))
WORK = PRIVATE / "planner"
WORK.mkdir(mode=0o700, exist_ok=True)
CODEX = (
    shutil.which("codex")
    or "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
)
OPS = ["launch", "home", "screen", "status", "keys", "tap", "swipe", "wait"]


def obj(**props):
    return dict(type="object", properties=props, required=list(props), additionalProperties=False)


def arr(items):
    return dict(type="array", items=items)


string = {"type": "string"}
schema = obj(
    note=string,
    tasks=arr(
        obj(
            device=string,
            title=string,
            steps=arr(obj(op=dict(type="string", enum=OPS), value=string)),
        )
    ),
)
if __name__ == "__main__":
    (ROOT / "plan.schema.json").write_text(json.dumps(schema))


def parse(op, v):
    if op not in OPS or not isinstance(v, str):
        raise ValueError("操作格式不正确")
    if op == "launch":
        if not re.fullmatch("[a-zA-Z0-9.-]{3,150}", v):
            raise ValueError("App 标识不正确")
        return {"bundle": v}
    if op == "keys":
        if not 0 < len(v) <= 300:
            raise ValueError("一次输入 1 至 300 个字符")
        return {"text": v}
    if op in ("tap", "swipe", "wait"):
        pts = [int(x) for x in v.split(",")]
        if not all(0 <= x <= 6000 for x in pts):
            raise ValueError("坐标超出范围")
        if op == "tap" and len(pts) == 2:
            return dict(points=[pts])
        if op == "swipe" and len(pts) == 5 and 100 <= pts[4] <= 2000:
            return dict(zip(("x1", "y1", "x2", "y2", "ms"), pts))
        if op == "wait" and len(pts) == 1 and 100 <= pts[0] <= 5000:
            return dict(seconds=pts[0] / 1000)
        raise ValueError("坐标或时间不正确")
    if v:
        raise ValueError("多余的操作参数")
    return {}


def validate(plan, devices):
    if len(plan["tasks"]) > len(devices):
        raise ValueError("任务数量超限")
    used = set()
    for job in plan["tasks"]:
        if job["device"] not in devices or job["device"] in used:
            raise ValueError("设备分配有误")
        used.add(job["device"])
        if not 1 <= len(job["steps"]) <= 16:
            raise ValueError("单台手机限 1 至 16 步")
        for st in job["steps"]:
            parse(st["op"], st["value"])
    return plan


async def make_plan(text, devices):
    prompt = """你只做手机任务分配，按给定 JSON schema 输出中文计划，禁止使用任何工具和执行动作。只允许分配给给定设备 ID，按 ID 或用户指定的顺序分别分配，一台最多一项，最多 16 步。只有用户明确要求全部时才向全部广播。note 说明分配结果，title 概括目的且不要带敏感细节。可用的 op 及字符串 value 如下。
launch 用合法 bundle id，如 com.apple.calculator、com.apple.mobilesafari、com.apple.Preferences。home、screen、status 用空字符串。screen 表示在本机管理页显示最新截图，status 为读取状态。tap 的格式为 x,y。swipe 为 x1,y1,x2,y2,毫秒。坐标是屏幕原始像素，只有用户明确提供坐标时才允许使用。keys 输入普通文字，用户须已聚焦输入框。wait 毫秒 100 至 5000。不要编造页面内容或猜坐标。用户要求查看、截图时最后加 screen。不能自动操作的步骤在 note 说明需要手动完成，不能自动执行任何步骤时 tasks 返回空列表。不要发送外部消息、下单、支付、删除、处理账号密码、验证、人机安全授权或改变安全设置。不要提出可执行代码。
"""
    payload = json.dumps({"设备": devices, "用户要求": text}, ensure_ascii=False)
    proc = await asyncio.create_subprocess_exec(
        CODEX,
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--no-subagents",
        "--disable",
        "apps",
        "--disable",
        "plugins",
        "--disable",
        "shell_tool",
        "--disable",
        "unified_exec",
        "--skip-git-repo-check",
        "--no-read-memories",
        "--sandbox",
        "read-only",
        "--web-search",
        "disabled",
        "--output-schema",
        str(ROOT / "plan.schema.json"),
        "-",
        cwd=WORK,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate((prompt + payload).encode()), 100)
        if proc.returncode:
            raise RuntimeError("Codex 规划失败，请检查本机登录和网络")
        return validate(json.loads(out), devices)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
