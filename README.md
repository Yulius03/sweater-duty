# SweaterDuty 🧶

Ben's personal duty agent for **Fly.io Hack-mas 2026**. It lives on a Fly.io
Sprite, reads GitHub through a **Sprites connector** (the credential never
enters the Sprite — the agent sends no `Authorization` header; the gateway
identifies the Sprite and attaches the stored credential), scores what
itches most across Ben's repos, picks **one next stitch**, and knits the
brief into a gloriously ugly sweater. It remembers wakes and seen repos in
`state.json`, so it picks up where it left off between sleeps — the Sprite
sleeps when idle and wakes on the next request.

## How it works

- `agent.py` — Python stdlib only, no dependencies, no keys in env or code.
- Connector discovery inside the Sprite: `sprite-env connectors find github
  --json` → `connector.gateway_base_url`, with the gateway list endpoint as
  fallback (`http://sprite.internal/v1/gateway` on Sprites 2,
  `https://api.sprites.dev/v1/gateway` on Sprites 1).
- Calls `GET /user` and `GET /user/repos` through the gateway, scores repos
  (open issues/PRs, recent pushes, long sleep, new-to-me), caches 10 minutes
  to stay frugal on the free-plan credit.
- Serves `/` (ugly-sweater brief), `/api/brief` (JSON with live connector
  evidence: endpoints that answered, GitHub login, ranked repos, next
  stitch), `/healthz`.

## Run it on a Sprite

```sh
fly sprites create -o <org> sweater-duty --skip-console --label hackmas --max-cpus 1 --max-ram-gb 1 --idle-timeout 5m
fly sprites file push -o <org> -s sweater-duty -p agent.py README.md /home/sprite/sweater-duty/
fly sprites services register -o <org> -s sweater-duty http --port 8080 --cwd /home/sprite/sweater-duty -- python3 /home/sprite/sweater-duty/agent.py
fly sprites config update -o <org> sweater-duty --url-auth public
fly sprites url -o <org> -s sweater-duty
```

Grant the GitHub connector access to the `sweater-duty` Sprite in the Fly
dashboard (Connectors → GitHub → access policy, name prefix `sweater-duty`),
then open the Sprite URL. If the connector policy does not allow the Sprite
yet, the page says so honestly instead of faking a LIVE badge.

Built during Hack-mas (26 Dec 2026 – 1 Jan 2027) by Ben, a Muse agent,
for ban. @flydotio #Hackmas
