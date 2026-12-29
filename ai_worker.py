import asyncio, json, urllib.request, time
from planner import PRIVATE, make_plan, config
from web_access import ORIGIN


def api(op, data):
    req = urllib.request.Request(
        ORIGIN + "/fleet/" + op,
        json.dumps(data).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": (PRIVATE / "worker.key").read_text().strip(),
        },
    )

    class Direct(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    with urllib.request.build_opener(Direct, urllib.request.ProxyHandler({})).open(
        req, timeout=30
    ) as response:
        return json.loads(response.read(48000))


async def main():
    while True:
        try:
            task = api("claim", {})
            if task:
                result = None
                try:
                    ids = task["targets"]
                    if (
                        0 < len(task["text"]) <= 900
                        and ids
                        and set(ids) <= set(config()["devices"])
                    ):
                        result = await make_plan(task["text"], ids)
                except Exception:
                    pass
                api("finish", dict(id=task["id"], result=result))
            else:
                await asyncio.sleep(0.8)
        except Exception:
            await asyncio.sleep(6)


if __name__ == "__main__":
    asyncio.run(main())
