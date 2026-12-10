#!/usr/bin/env bash
# cloudflare_lock.sh — LAST step, only after domailit.com has worked through Cloudflare
# for a few days. Run as root on the server:
#   bash /opt/domailit/deploy/cloudflare_lock.sh          lock: website only through Cloudflare
#   bash /opt/domailit/deploy/cloudflare_lock.sh unlock   undo: open to everyone again
#
# Locked, the server answers web requests (ports 80/443) ONLY from Cloudflare, so
# attackers can't skip Cloudflare's protection by using the server's IP directly.
# SSH (your laptops) is not affected. Email is not affected (it goes through Resend).
set -euo pipefail

if [ "${1:-}" = "unlock" ]; then
  ufw status numbered | grep -E "(80|443)/tcp.*ALLOW IN.*cloudflare" | awk -F'[][]' '{print $2}' | sort -rn |
    while read -r n; do ufw --force delete "$n" >/dev/null; done
  ufw allow "Nginx Full" >/dev/null
  echo "✅ Unlocked: the website answers everyone again."
  exit 0
fi

v4=$(curl -fsS --max-time 20 https://www.cloudflare.com/ips-v4)
v6=$(curl -fsS --max-time 20 https://www.cloudflare.com/ips-v6)
added=0
for range in $v4 $v6; do
  [[ $range =~ ^[0-9a-fA-F:.]+/[0-9]{1,3}$ ]] || continue
  ufw allow proto tcp from "$range" to any port 80,443 comment cloudflare >/dev/null
  added=$((added + 1))
done
if [ "$added" -lt 10 ]; then
  echo "❌ Cloudflare's address list looks wrong. Nothing was locked."
  exit 1
fi
ufw delete allow "Nginx Full" >/dev/null 2>&1 || true
ufw allow OpenSSH >/dev/null
echo "✅ Locked: the website now answers only through Cloudflare ($added ranges). SSH is still open."
echo "   Undo any time:  bash /opt/domailit/deploy/cloudflare_lock.sh unlock"
