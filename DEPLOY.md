# Deploying the Page Agent to a VPS

This runs the webhook and the dashboard in Docker. HTTPS comes from the server's existing web server (CloudPanel, section 4a) or, on a bare server, from the bundled Caddy.

Last updated: 11 December 2026.

## What you need

- A VPS with Docker Engine and the Docker Compose plugin. 1 vCPU and 1 GB RAM is enough.
- A domain or subdomain for the dashboard, for example `agent.tamiz.pro`.
- Ports 80 and 443 open in the VPS firewall, for the web server that handles HTTPS.

## 1. Point the domain at the VPS

At the DNS provider for `tamiz.pro`, add an `A` record: `agent` → your VPS's IPv4 address. If the VPS has IPv6, add an `AAAA` record too.

Check it before going on:

```bash
dig +short agent.tamiz.pro
```

## 2. Copy the project to the VPS

```bash
git clone https://github.com/tamiz-uddin/fb-page-agent.git
cd fb-page-agent
```

The repository is private, so the VPS needs access: use a deploy key, or `gh auth login`.

## 3. Create `fb_agent/.env` on the VPS

Copy the example and fill it in on the server. Never commit this file.

```bash
cp fb_agent/.env.example fb_agent/.env
nano fb_agent/.env
```

Fill in the same Meta and LLM values as on your laptop, then set up the dashboard login:

```bash
# Prints ADMIN_PASSWORD_HASH=...  Paste that line into fb_agent/.env
docker run --rm -it -v "$PWD/fb_agent:/w" -w /w python:3.14-slim python auth.py hash

# Prints a random string for SESSION_SECRET
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Also set `PUBLIC_URL=https://agent.tamiz.pro` (used in data deletion confirmations).

Set `AGENT_TIMEZONE` to the timezone times should be shown and reasoned about in — for example `AGENT_TIMEZONE=Asia/Dhaka` (the default). A VPS clock is often UTC, and without this the agent's idea of "today", opening hours and follow-up times can be hours off. Use an IANA name (`Asia/Dhaka`, `Europe/London`, ...); an unknown name falls back to `Asia/Dhaka` instead of stopping the server. When deploying with GitHub Actions, put the line in the `ENV_CONTENT` secret (or `ENV_OVERRIDES`). Restart the app after changing it.

Leave `DATABASE_URL`, `DATABASE_PATH` and `KNOWLEDGE_FILE` out of `fb_agent/.env`: Compose connects the app to its PostgreSQL container and keeps the knowledge file in the `/data` volume.

Use a **System User** token in production: in Meta Business settings, go to Users > System users, add one, assign the app and the Page, and generate a token with the Page permissions. Meta says these do not expire on a timer (they can still be revoked). A token from Graph API Explorer is tied to your personal login and can stop working. The Settings page shows the token type and expiry.

The AI provider and its key can be set after the first sign-in on **Settings > AI model**; nothing about it is needed in `.env`.

## 4. Start it

```bash
# .env next to docker-compose.yml (not fb_agent/.env)
echo "POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" > .env
chmod 600 .env
docker compose up -d --build
docker compose logs -f
```

Then set up HTTPS (section 4a for CloudPanel), open `https://agent.tamiz.pro` and sign in.

## 4a. HTTPS through CloudPanel (or another existing web server)

If the server already runs CloudPanel, Nginx or Apache on ports 80 and 443, leave Caddy off (the default) and let that web server forward the domain to the app, which listens on `127.0.0.1:8000` only.

In CloudPanel:

1. **Sites > Add Site > Create a Reverse Proxy.**
2. Domain name: `agent.tamiz.pro`. Reverse proxy URL: `http://127.0.0.1:8000`. Pick a site user and save.
3. Open the new site, go to **SSL/TLS > Actions > New Let's Encrypt Certificate**, and create it.

If port 8000 is already used by one of your PM2 apps, put `APP_PORT=8010` (any free port) in the `.env` next to `docker-compose.yml` and use that port in the proxy URL. Check with `ss -ltnp | grep 8000`.

Live dashboard updates already send `X-Accel-Buffering: no`, so Nginx needs no extra settings for streaming.

**Required: the proxy must overwrite `X-Forwarded-For`, not append to it.** The dashboard locks an IP out after 5 wrong login attempts, keyed on the client address the app sees. If the proxy appends (`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`, a common default), a client can send its own `X-Forwarded-For` value first and rotate it to dodge the lockout. The app only trusts forwarded headers from loopback/private proxy addresses (never `*`) and reads the chain from the right, which already defeats a spoofed first entry for public clients — but overwriting is still required, in particular so clients on private/LAN addresses cannot spoof either. In the site's Nginx config (in CloudPanel, the site's vhost / Nginx settings for the reverse-proxy site), make the proxy block set:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Connection "";
}
```

Then reload Nginx (`nginx -t && systemctl reload nginx`, or CloudPanel's reload) and check the site still loads. For Apache, the equivalent is `RequestHeader set X-Forwarded-For "%{REMOTE_ADDR}s"` (with `mod_headers`) alongside `ProxyPass`. The bundled Caddy profile already overwrites the header (see `Caddyfile`).

If your proxy reaches the app from an address outside loopback/private ranges, set `FORWARDED_ALLOW_IPS` in `fb_agent/.env` to that proxy's exact address or CIDR (comma-separated) and restart; never set it to `*` — the container refuses a value containing `*` and falls back to loopback/private ranges. You can also narrow it, e.g. `FORWARDED_ALLOW_IPS=127.0.0.1,172.16.0.0/12` for the usual Docker bridge. Do not publish the app port on a public interface: keep the Compose `127.0.0.1:` binding so only the proxy can reach it.

Memory is capped in `docker-compose.yml` (app 350 MB, database 256 MB) so this app cannot take memory from the other apps on the server.

On a server with no web server of its own, start Caddy too: `docker compose --profile caddy up -d`, with `DOMAIN` set in `.env`.

## 5. Point Meta at the new address

1. In the Meta app dashboard, go to the webhook settings for the **Page** object.
2. Set the callback URL to `https://agent.tamiz.pro/webhook`, with the same verify token as `FB_VERIFY_TOKEN`.
3. Click **Verify and save**.
4. Re-run the subscription check from the server:

   ```bash
   docker compose exec app python setup_page.py
   ```

5. Open **Settings** in the dashboard and press **Re-check**. Both the token and the webhook rows should be green.

You can then stop cloudflared and the server on your laptop. Only one copy may receive the webhook.

## 6. Meta app setup and going live

See [meta/META_SETUP.md](meta/META_SETUP.md): the public pages, app settings, App Review and Live mode.

## Updating

```bash
git pull
docker compose up -d --build
```

## Deploys with GitHub Actions

`.github/workflows/ci-cd.yml` never runs on its own. Start it from the repository's **Actions** tab: choose **CI/CD**, then **Run workflow**, pick the branch, and tick **Deploy** to release it. Without the tick it only runs the checks.

1. **Backend tests**: pytest, including the PostgreSQL test against a throwaway database.
2. **Dashboard build**: type check and Vite build.
3. **Docker image**: built on every run. When deploying, it is pushed to `ghcr.io/tamiz-uddin/fb-page-agent`, tagged `sha-<commit>` and `main`.
4. **Deploy** (only with **Deploy** ticked, only from `main`, and only after everything above passes): copies `docker-compose.yml` and `Caddyfile` to the VPS over SSH, writes `fb_agent/.env` and `.env` from the `ENV_CONTENT` secret, pulls the new image and restarts. The database is not touched. Schema migrations run when the app starts.

### One-time setup

On the VPS:

```bash
# A user for deploys, allowed to run Docker
sudo adduser deploy            # sets a password; use 20+ random characters
sudo usermod -aG docker deploy
sudo mkdir -p /opt/fb-page-agent/fb_agent && sudo chown -R deploy /opt/fb-page-agent
# No .env files needed here: the deploy writes them from GitHub secrets.
```

The deploy can sign in with **a password** or **an SSH key**.

**Password.** The VPS must allow password logins for SSH (`PasswordAuthentication yes` in `/etc/ssh/sshd_config`, the default on most images). Password logins are open to guessing from the whole internet, so:

- give `deploy` a long random password (`python3 -c "import secrets; print(secrets.token_urlsafe(24))"`), not one you use anywhere else;
- install `fail2ban` (`sudo apt install fail2ban`), which blocks an IP after repeated wrong passwords;
- keep root logins off (`PermitRootLogin no` or `prohibit-password`).

**SSH key** (safer, and you can turn password logins off afterwards). On your computer:

```bash
ssh-keygen -t ed25519 -N "" -C "github-deploy" -f ./deploy_key
ssh-copy-id -i ./deploy_key.pub deploy@agent.tamiz.pro
```

Either way, record the server's host key so the workflow can tell it is talking to your VPS:

```bash
ssh-keyscan agent.tamiz.pro      # compare with: ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub on the VPS
```

In GitHub, open the repository's **Settings > Secrets and variables > Actions** and add these as **repository secrets**:

| Name | Value |
|---|---|
| `VPS_HOST` | `agent.tamiz.pro` or the VPS IP |
| `VPS_USER` | `deploy` |
| `VPS_PASSWORD` | the `deploy` user's password (password sign-in) |
| `VPS_SSH_KEY` | or: contents of `deploy_key`, the private half (key sign-in; used if both are set) |
| `VPS_KNOWN_HOSTS` | the `ssh-keyscan` output, after checking the fingerprint |
| `ENV_CONTENT` | the app's whole `.env` (next section) |
| `VPS_PORT` | optional, default 22 |
| `VPS_APP_DIR` | optional, default `/opt/fb-page-agent` |
| `APP_URL` | optional, `https://agent.tamiz.pro`, for the health check |

### App settings: the `ENV_CONTENT` secret

Put the whole contents of the app's `.env` in one repository secret, **`ENV_CONTENT`**. Each deploy writes it to `fb_agent/.env` on the VPS, and copies its `POSTGRES_PASSWORD` (and `APP_PORT`, if set) into the `.env` beside `docker-compose.yml`. Both files are owner-readable only, and the previous version is kept as `.env.bak`.

Start from `fb_agent/.env.example`. It must contain, with values:

```
FB_APP_ID=
FB_APP_SECRET=
FB_VERIFY_TOKEN=
FB_PAGE_ACCESS_TOKEN=         # the System User token (step 3)
FB_PAGE_ID=
ADMIN_USERNAME=
ADMIN_PASSWORD_HASH=          # output of: python auth.py hash
SESSION_SECRET=               # python3 -c "import secrets; print(secrets.token_urlsafe(48))"
POSTGRES_PASSWORD=            # python3 -c "import secrets; print(secrets.token_urlsafe(32))"
PUBLIC_URL=https://agent.tamiz.pro
DRY_RUN=false
```

Optional lines: `TELEGRAM_BOT_TOKEN`, `RETENTION_DAYS`, `APP_PORT`, `AGENT_TIMEZONE` (default `Asia/Dhaka`), `FORWARDED_ALLOW_IPS` (never `*`; see section 4a), and the AI provider settings (`LLM_PROVIDER`, `MISTRAL_API_KEY`, `MISTRAL_MODEL`, ...; Settings > AI model in the dashboard can set these instead). Leave out `DATABASE_URL`, `DATABASE_PATH`, `KNOWLEDGE_FILE` and `COOKIE_SECURE`: Compose sets them.

If a required line is missing or empty, the deploy stops before changing anything on the VPS. Wrap any value that contains `$` in single quotes, so Compose does not treat it as a variable.

Two values must stay the same once the app is running:

- **`SESSION_SECRET`** encrypts the stored two-step sign-in secret and the AI keys saved in the dashboard. Changing it makes them unreadable: you would set up two-step sign-in and the AI key again.
- **`POSTGRES_PASSWORD`** is fixed when the database is first created. Changing it later does not change the database's password, and the app can no longer connect. If the server already has a `.env`, copy its `POSTGRES_PASSWORD` into `ENV_CONTENT` before the first deploy.

For non-secret switches, set the repository **variable** `ENV_OVERRIDES` (Settings > Secrets and variables > Actions > Variables) to `KEY=value` lines, for example `DRY_RUN=false`. They replace the same keys from `ENV_CONTENT` on the next deploy, so you do not have to re-enter the whole secret. For secret values, such as a new `FB_PAGE_ACCESS_TOKEN`, use the repository **secret** `ENV_SECRET_OVERRIDES` in the same `KEY=value` format instead.

GitHub does not show a secret's value after saving it. Keep your own copy somewhere safe, such as a password manager, and to change a setting, paste the whole updated content into `ENV_CONTENT` and run the workflow again with **Deploy** ticked.

With a key, delete `deploy_key` from your computer afterwards. The password or key is only ever read from GitHub's encrypted secrets and is removed from the runner when the job ends. The workflow signs in to the registry on the VPS with its own short-lived token and signs out after pulling, so no registry password is stored there.

To run the deployed image by hand on the VPS, set `APP_IMAGE` first; without it Compose builds from source:

```bash
cat deployed.txt                      # APP_IMAGE=ghcr.io/...:sha-<commit>
export $(cat deployed.txt) && docker compose up -d --no-build
```

**Rolling back:** re-run the deploy job of an earlier successful run in the Actions tab. If the newer version changed the database schema, restore a backup as well; migrations are not reversed automatically.

The database lives in the `db-data` volume and the knowledge file in `app-data`; both survive rebuilds. Schema changes run automatically when the app starts.

## Backups

```bash
docker compose exec -T db pg_dump -U agent -Fc agent > agent-$(date +%F).dump
docker compose cp app:/data/knowledge.md ./knowledge-backup.md
```

Restore with `docker compose exec -T db pg_restore -U agent -d agent --clean < agent-YYYY-MM-DD.dump`. The dumps contain customer messages: keep them encrypted and delete old ones.

### Moving from the earlier SQLite version

Earlier versions kept data in `/data/agent.db`. The new version starts with an empty PostgreSQL database; the old file stays in the `app-data` volume untouched. Message history is deleted after `RETENTION_DAYS` anyway, so most installs can simply start fresh.

## Security notes

- The dashboard has one admin account. Use a password of 16 or more characters. Five wrong attempts from one IP lock that IP out for 15 minutes. That only works if the reverse proxy overwrites `X-Forwarded-For` with the real client address (section 4a) and forwarded headers are trusted from loopback/private proxy addresses only, never `*`.
- Login cookies are `HttpOnly`, `Secure` and `SameSite=Strict`, and expire after 7 days.
- Keep the app at **one** worker. The live stream and the login lockout are held in memory.
- Only the web server is public. The app listens on 127.0.0.1 only, and the database only on the internal Docker network.
- Firewall everything except 22, 80 and 443. SSH keys are safer than passwords; if you use a password, make it long and random and run fail2ban.

## Privacy

The dashboard stores the text of every message and comment, the sender's Facebook ID and, for comments, their name. It deletes them after `RETENTION_DAYS` (30 by default).

- **Data residency.** Choose where the VPS is located deliberately. If the Page serves Australian customers, this is personal information under the Australian Privacy Act 1988, and APP 8 applies when it is sent or stored overseas.
- **AI provider.** The provider chosen on Settings > AI model receives every message. Review its data terms (training opt-out, region) before going live with real people.
- **Getting advice.** This is background, not legal advice. Check your obligations with a privacy professional.
