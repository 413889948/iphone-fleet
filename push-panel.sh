#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
IP="$(python3 -c 'from site_config import IP;print(IP)')"
remote() { ssh -S "$HOME/.config/iphone-cloud/deploy.sock" -o BatchMode=yes -o StrictHostKeyChecking=yes "root@$IP" "$@"; }
test -f site.json
remote 'install -d -m 755 /opt/iphone-cloud/dashboard'
COPYFILE_DISABLE=1 tar -cf - site.json site_config.py client.py wire.py planner.py plan.schema.json web_access.py wifi.py gateway.py encoder.py dashboard.py native_link.py pairing.py invitations.py static fleet-dashboard.service | remote 'cd /opt/iphone-cloud/dashboard && tar xf - && chmod 755 static && chmod 644 *.py *.service *.json static/*'
for file in worker.digest vault;do remote "umask 077;cat >/opt/iphone-cloud/dashboard/$file" < "$HOME/.config/iphone-cloud/$file";done
remote 'cd /opt/iphone-cloud/dashboard && install -m644 fleet-dashboard.service /etc/systemd/system && systemctl daemon-reload && systemctl enable fleet-dashboard && systemctl restart fleet-dashboard && sleep 1 && systemctl is-active fleet-dashboard'
