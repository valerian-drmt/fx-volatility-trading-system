# nginx

**Up:** [the map](../README.md) · [components](README.md)

## What it does

nginx is the only container the internet can reach. It terminates TLS, sends
the security headers, limits how fast one address may call, and routes each
request to the desk's static files or to the api.

![nginx receives HTTPS from the browser, proxies the static desk and the api, and upgrades WebSocket connections](../diagrams/component-nginx.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| Browser | HTTPS on 443 (80 redirects), behind CloudFront | the public address |
| [frontend](frontend.md) | proxy to the frontend container | `/fx-volatility-trading-system/` |
| [api](api.md) | proxy, and WebSocket upgrade | `.../api/` and `.../ws/` |

## Settings

All in `infrastructure/nginx/nginx.conf`:

- 30 requests a second per address on the api; 40 WebSocket connections per address.
- The Content-Security-Policy: scripts from the site only; the Docs view may
  fetch pages and images from GitHub.
- The api and the desk are looked up by name every 10 seconds, so a container
  recreated by hand is followed without a reload.

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| `502` on the whole site | the certificate nginx holds in memory expired, or the api is down | [symptoms](../operations/symptoms.md) |
| A config change is "deployed" and nothing changes | the config is a mounted file: a changed file needs a **restart**, not a reload | [runbooks, reboot section](../operations/runbooks.md#1-reboot) |
| The certificate expires soon | renewal failed | the daily certificate check mails 14 days before: [alerting](../operations/alerting.md) |

## Where the code is

`infrastructure/nginx/` (`nginx.conf` for prod, `nginx-dev.conf` locally,
`frontend.conf` inside the desk's own container).
