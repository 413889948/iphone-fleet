import http.client, socket, ssl, json, time, secrets, base64
from cryptography.fernet import Fernet


def post(config, name, path, token, data=None):
    # Verification is mandatory on both endpoints.
    if config.get("loopback"):
        c = http.client.HTTPConnection("127.0.0.1", 19096, timeout=23)
        try:
            c.request(
                "POST",
                "/v1/" + path,
                json.dumps(data or {}).encode(),
                {
                    "Authorization": "Bearer " + token,
                    "X-Device": name,
                    "Content-Type": "application/json",
                },
            )
            r = c.getresponse()
            if r.status != 200:
                raise RuntimeError("Relay HTTP " + str(r.status))
            return json.loads(r.read(3200000))
        finally:
            c.close()
    authority = "iphone-cloud.internal"
    if config.get("public_cert"):
        import certifi, urllib3

        # Same fixed IP, its public CA certificate, and a separate Nginx HTTP virtual host.
        pool = urllib3.HTTPSConnectionPool(
            config["ip"],
            port=443,
            assert_hostname=config.get("cert_host", config["ip"]),
            cert_reqs="CERT_REQUIRED",
            ca_certs=certifi.where(),
            timeout=urllib3.Timeout(connect=6, read=26),
        )
        try:
            r = pool.urlopen(
                "POST",
                "/v1/" + path,
                body=json.dumps(data or {}).encode(),
                headers={
                    "Host": authority,
                    "Authorization": "Bearer " + token,
                    "X-Device": name,
                    "Content-Type": "application/json",
                },
                retries=False,
                redirect=False,
                preload_content=False,
            )
            if r.status != 200:
                raise RuntimeError("Relay HTTP " + str(r.status))
            return json.loads(r.read(3200000))
        finally:
            pool.close()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=config["cert"])
    c = http.client.HTTPSConnection(authority, timeout=26, context=ctx)
    try:
        with socket.create_connection((config["ip"], 443), timeout=6) as raw:
            c.sock = ctx.wrap_socket(raw, server_hostname=authority)
            c.sock.settimeout(26)
            c.request(
                "POST",
                "/v1/" + path,
                json.dumps(data or {}).encode(),
                {
                    "Authorization": "Bearer " + token,
                    "X-Device": name,
                    "Content-Type": "application/json",
                    "Connection": "close",
                },
            )
            r = c.getresponse()
            if r.status != 200:
                raise RuntimeError(
                    "Relay HTTP "
                    + str(r.status)
                    + " "
                    + {
                        401: "unauthorized",
                        409: "busy or expired",
                        503: "offline",
                        504: "unconfirmed, do not repeat blindly",
                    }.get(r.status, "")
                )
            return json.loads(r.read(3200000))
    finally:
        c.close()


def seal(key, obj):
    return Fernet(key.encode()).encrypt(json.dumps(obj, ensure_ascii=False).encode()).decode()


def unseal(key, msg, ttl):
    return json.loads(Fernet(key.encode()).decrypt(msg.encode(), ttl=ttl))
