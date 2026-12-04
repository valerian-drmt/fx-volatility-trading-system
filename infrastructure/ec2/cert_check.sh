#!/bin/sh
# TLS certificate expiry guard (audit 08, OPS-22).
#
# Daily cron (installed by setup.sh / re-installed by remote-deploy.sh). It
# reads the certificate nginx SERVES on :443, not the file on disk: certbot
# can renew the file while a long-running nginx keeps the old one in memory
# (prod, 2026-10-04: CloudFront answered 502 on an expired origin
# certificate). Under WARN_DAYS it publishes one message a day to the SNS
# topic (instance role, sns:Publish). The domain is HSTS: an expired
# certificate is a hard outage, with no "continue anyway" in the browser.
set -eu

TOPIC="${ALARM_TOPIC_ARN:-arn:aws:sns:eu-west-1:552269855056:fxvol-alarms}"
REGION="${AWS_REGION:-eu-west-1}"
DOMAIN="${CERT_DOMAIN:-valeriandarmente.dev}"
WARN_DAYS="${CERT_WARN_DAYS:-14}"
STATE=/run/fxvol-cert-check.last
COOLDOWN_S=82800

end="$(echo | openssl s_client -connect 127.0.0.1:443 -servername "$DOMAIN" 2>/dev/null \
        | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)" || end=""
if [ -z "$end" ]; then
  subject="[fxvol WARNING] no certificate read on :443"
  body="fxvol host $(hostname): nginx served no readable certificate for ${DOMAIN} on 127.0.0.1:443. Is nginx up?"
else
  days=$(( ( $(date -d "$end" +%s) - $(date +%s) ) / 86400 ))
  [ "$days" -lt "$WARN_DAYS" ] || { echo "cert_check: ${days} days left"; exit 0; }
  subject="[fxvol WARNING] certificate expires in ${days} days"
  body="fxvol host $(hostname): the certificate nginx serves for ${DOMAIN} expires on ${end} (${days} days).
Renew: sudo certbot renew, then: docker exec fxvol-nginx nginx -s reload
If the file on disk is already renewed, the reload alone is the fix."
fi

now="$(date +%s)"
if [ -f "$STATE" ] && [ $((now - $(cat "$STATE" 2>/dev/null || echo 0))) -lt "$COOLDOWN_S" ]; then
  exit 0
fi
echo "$now" > "$STATE"
aws sns publish --region "$REGION" --topic-arn "$TOPIC" --subject "$subject" --message "$body" >/dev/null \
  || echo "cert_check: sns publish failed (role missing sns:Publish?)" >&2
echo "cert_check: alert sent (${subject})"
