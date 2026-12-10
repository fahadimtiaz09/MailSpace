#!/usr/bin/env bash
# cloudflare_realip.sh — run ONCE on the server (as root) before turning on Cloudflare.
#   bash /opt/domailit/deploy/cloudflare_realip.sh
#
# Behind Cloudflare, every request reaches nginx from a Cloudflare address.
# Without this, DoMailit would think every visitor is the same person, so the
# login/sign-up limits would block everyone together.
#
# This tells nginx: when a request comes FROM Cloudflare, the visitor's real
# address is in the CF-Connecting-IP header. Requests from anywhere else are
# not trusted, so nobody can fake their address. Safe to run before or after
# the switch, and again at any time. A weekly job keeps Cloudflare's list fresh.
set -euo pipefail

CONF=/etc/nginx/conf.d/cloudflare-realip.conf
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT

v4=$(curl -fsS --max-time 20 https://www.cloudflare.com/ips-v4)
v6=$(curl -fsS --max-time 20 https://www.cloudflare.com/ips-v6)

{
  echo "# Cloudflare's addresses — made by deploy/cloudflare_realip.sh on $(date -u +%F). Do not edit."
  for range in $v4 $v6; do
    # only lines that really look like IP ranges
    if [[ $range =~ ^[0-9a-fA-F:.]+/[0-9]{1,3}$ ]]; then
      echo "set_real_ip_from $range;"
    fi
  done
  echo "real_ip_header CF-Connecting-IP;"
} > "$TMP"

count=$(grep -c set_real_ip_from "$TMP" || true)
if [ "$count" -lt 10 ]; then
  echo "❌ Cloudflare's address list looks wrong ($count ranges). Nothing changed."
  exit 1
fi

[ -f "$CONF" ] && cp "$CONF" "$CONF.bak"
install -m 644 "$TMP" "$CONF"
if nginx -t 2>/dev/null; then
  systemctl reload nginx
  echo "✅ nginx now sees visitors' real addresses behind Cloudflare ($count Cloudflare ranges)."
else
  if [ -f "$CONF.bak" ]; then mv "$CONF.bak" "$CONF"; else rm -f "$CONF"; fi
  echo "❌ nginx did not accept the change, so it was undone (nothing changed)."
  nginx -t || true
  exit 1
fi

# Refresh the list every week (Cloudflare adds addresses now and then)
if [ "$(readlink -f "$0")" != /etc/cron.weekly/domailit-cloudflare-ips ]; then
  install -m 755 "$(readlink -f "$0")" /etc/cron.weekly/domailit-cloudflare-ips
  echo "✅ Weekly refresh is on (/etc/cron.weekly/domailit-cloudflare-ips)."
fi
