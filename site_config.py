"""Site-specific values stay outside git."""

from pathlib import Path
import json, ipaddress, re

site = Path(__file__).with_name("site.json")
settings = json.loads(site.read_text()) if site.is_file() else {}
IP = str(ipaddress.IPv4Address(settings.get("ip", "192.0.2.10")))
CERT_HOST = settings.get("cert_host", IP)
if not re.fullmatch(r"[A-Za-z0-9.-]+", CERT_HOST):
    raise ValueError("cert_host")
PORT = settings.get("port", 18868)
if type(PORT) is not int or not 1 <= PORT <= 65535:
    raise ValueError("port")
ORIGIN = "https://" + IP + ("" if PORT == 443 else f":{PORT}")
BIND = str(ipaddress.IPv4Address(settings.get("bind", "127.0.0.1")))
if not ipaddress.ip_address(BIND).is_private or BIND == "0.0.0.0":
    raise ValueError("only private proxy address")

# Deployment-specific values come from the ignored site.json.
REPOSITORY = settings.get("repository", "")
if REPOSITORY and not re.fullmatch(r"https://github[.]com/[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", REPOSITORY):
    raise ValueError("repository must be the public HTTPS repository URL without .git")
NATIVE_DEVICE = settings.get("native_device", "")
if NATIVE_DEVICE and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", NATIVE_DEVICE):
    raise ValueError("native_device")
