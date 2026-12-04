# A setting reaches every engine

**Up:** [the map](../README.md) · [flows](README.md)

What happens when a setting is saved on the desk?

![The trader saves a setting, the api validates it, stores a new version in Postgres, publishes on a Redis channel, and the engines apply it on their next cycle](../diagrams/flow-config-change.svg)

## The steps

| # | Where | What happens |
|---|---|---|
| 1 | [frontend](../components/frontend.md) | The trader, signed in, changes a value in the Settings view. |
| 2 | [api](../components/api.md) | The change is merged into the current settings and validated. An invalid change is refused (422) and nothing is stored. |
| 3 | [postgres](../components/postgres.md) | A **new version** is appended. Versions are never edited: going back is a new version equal to an old one. |
| 4 | [redis](../components/redis.md) | The api publishes the new version on `config:changed`. |
| 5 | engines | Each engine that uses the settings takes the new version when the message arrives; its next cycle runs with it. |

## What to know

- **No restart.** A setting change never restarts a container.
- **A missed message is not lost.** An engine reads the current version from
  Postgres when it starts, again whenever it reconnects to Redis, and every
  five minutes. An older version arriving late is ignored.
- **Two saves at once.** The second is answered 409 and must be saved again.
- **Not everything is a setting.** Cadences, ports and secrets are
  environment variables set by the deploy: [deployment](../operations/deployment.md),
  [secrets](../operations/secrets.md).
- **The trader's own limits** are settings too. They are the only limits an
  order is checked against: [the app is not the trader](../decisions/the-app-is-not-the-trader.md).
