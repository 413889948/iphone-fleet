from site_config import CERT_HOST, PORT
import sys, json, ipaddress, re, http.client, urllib.parse, secrets
from pathlib import Path
from client import config


def req(method, path, body=b"", ctype="application/x-www-form-urlencoded"):
    with_conn = http.client.HTTPConnection(ip, 9096, timeout=18)
    try:
        with_conn.request(method, "/api/" + path, body, {"Content-Type": ctype})
        r = with_conn.getresponse()
        data = r.read(200000)
        if r.status != 200:
            raise RuntimeError(str(r.status))
        obj = json.loads(data)
        if obj.get("code") != 1:
            raise RuntimeError("AScript rejected request, code " + str(obj.get("code")))
        return obj.get("data")
    finally:
        with_conn.close()


if __name__ == "__main__":
    name, ip, mode = sys.argv[1:4]
    if not ipaddress.IPv4Address(ip).is_private:
        raise ValueError("LAN only")
    c = config()
    status = req("POST", "status")
    if status["app"]["package"] != "com.aojoy.ascript.ios" or not status["automation"]["ready"]:
        raise RuntimeError("Not ready")
    print(
        "iOS",
        status["system"]["ios_version"],
        "AScript",
        status["app"]["version"],
        "running:",
        status["runtime"]["is_script_running"],
    )
    if mode == "check":
        sys.exit(0)
    if status["runtime"]["is_script_running"]:
        raise RuntimeError("Another AScript task is running")
    if mode == "start":
        project = sys.argv[4]
        if not re.fullmatch("CodexCloud_[a-f0-9]{8}", project):
            raise ValueError()
        req("GET", "module/run?name=" + project)
        print("AScript accepted run")
        sys.exit(0)
    source = Path("wire.py").read_text() + "\n" + Path("phone_transfer.py").read_text()
    if mode == "tls":
        source += (
            "\ntry:\n post("
            + repr(dict(ip=c["ip"], public_cert=True, cert_host=CERT_HOST))
            + ',"","list","invalid")\nexcept Exception as e:\n _result=type(e).__name__+" "+str(e)[:125]'
        )
        print(req("POST", "gp/eval", urllib.parse.urlencode({"code": source, "image": ""})))
        sys.exit(0)
    if mode != "upload":
        raise ValueError()
    project = "CodexCloud_" + secrets.token_hex(4)
    device = dict(
        name=name, ip=c["ip"], port=PORT, public_cert=True, cert_host=CERT_HOST, **c["devices"][name]
    )
    content = source + "\nDEVICE=" + repr(device) + "\n" + Path("phone.py").read_text()
    compile(content, "__init__.py", "exec")
    boundary = secrets.token_hex(16)
    data = (
        "--"
        + boundary
        + '\r\nContent-Disposition: form-data; name="files"; filename="__init__.py"\r\nContent-Type: application/octet-stream\r\n\r\n'
        + content
        + "\r\n--"
        + boundary
        + "--\r\n"
    ).encode()
    print("New project:", project, flush=True)
    req(
        "POST",
        "file/upload?"
        + urllib.parse.urlencode(
            {"path": "~/modules/" + project + "/__init__.py", "overwrite": "false"}
        ),
        data,
        "multipart/form-data; boundary=" + boundary,
    )
    print("AScript accepted upload")
