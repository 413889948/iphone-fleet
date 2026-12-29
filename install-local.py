import subprocess, sys, plistlib, os, time
from pathlib import Path

cwd = Path(__file__).resolve().parent
for unit, file in [("ai", "ai_worker.py"), ("local", "dashboard.py")]:
    label = "local.iphone-cloud." + unit
    p = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    domain = "gui/" + str(os.getuid())
    if p.exists():
        assert str(cwd) in p.read_text()
        subprocess.run(["launchctl", "bootout", domain + "/" + label], capture_output=True)
    cfg = dict(
        Label=label,
        ProgramArguments=[sys.executable, "-B", str(cwd / file)],
        WorkingDirectory=str(cwd),
        RunAtLoad=True,
        KeepAlive=True,
        ThrottleInterval=15,
        EnvironmentVariables={
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"
        },
    )
    p.write_bytes(plistlib.dumps(cfg))
    for i in range(15):
        r = subprocess.run(["launchctl", "bootstrap", domain, str(p)], capture_output=True)
        if r.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("Could not start " + label)
    print(label)
