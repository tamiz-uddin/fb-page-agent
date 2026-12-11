# Deploying the Page Agent to a VPS

This runs the webhook and the dashboard behind Caddy, which gets and renews the HTTPS certificate on its own.

Last updated: 11 December 2026.

## What you need

- A VPS with Docker Engine and the Docker Compose plugin. 1 vCPU and 1 GB RAM is enough.
- A domain or subdomain for the dashboard, for example `agent.example.com`.
- Ports 80 and 443 open in the VPS firewall. Caddy needs port 80 for the certificate challenge.

## 1. Point the domain at the VPS

At your DNS provider, add an `A` record: `agent` → your VPS's IPv4 address. If the VPS has IPv6, add an `AAAA` record too.

Check it before going on:

```bash
dig +short agent.example.com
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

Leave `DATABASE_URL`, `DATABASE_PATH` and `KNOWLEDGE_FILE` out of `fb_agent/.env`: Compose connects the app to its PostgreSQL container and keeps the knowledge file in the `/data` volume.

Use a long-lived Page access token in production. A User token expires within hours and the agent stops replying when it does. The Settings page in the dashboard shows the token type and expiry.

## 4. Start it

```bash
# .env next to docker-compose.yml (not fb_agent/.env)
echo "DOMAIN=agent.example.com" > .env
echo "POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
chmod 600 .env
docker compose up -d --build
docker compose logs -f
```

Wait for Caddy to log that it obtained a certificate, then open `https://agent.example.com` and sign in.

## 5. Point Meta at the new address

1. In the Meta app dashboard, go to the webhook settings for the **Page** object.
2. Set the callback URL to `https://agent.example.com/webhook`, with the same verify token as `FB_VERIFY_TOKEN`.
3. Click **Verify and save**.
4. Re-run the subscription check from the server:

   ```bash
   docker compose exec app python setup_page.py
   ```

5. Open **Settings** in the dashboard and press **Re-check**. Both the token and the webhook rows should be green.

You can then stop ngrok on your laptop.

## Updating

```bash
git pull
docker compose up -d --build
```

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

- The dashboard has one admin account. Use a password of 16 or more characters. Five wrong attempts from one IP lock that IP out for 15 minutes.
- Login cookies are `HttpOnly`, `Secure` and `SameSite=Strict`, and expire after 7 days.
- Keep the app at **one** worker. The live stream and the login lockout are held in memory.
- Only Caddy is published. The app container listens on the internal Docker network only.
- Firewall everything except 22, 80 and 443, and use SSH keys rather than passwords.

## Privacy

The dashboard stores the text of every message and comment, the sender's Facebook ID and, for comments, their name. It deletes them after `RETENTION_DAYS` (30 by default).

- **Data residency.** Choose where the VPS is located deliberately. If the Page serves Australian customers, this is personal information under the Australian Privacy Act 1988, and APP 8 applies when it is sent or stored overseas.
- **LLM provider.** The language model provider receives every message too. The current `OPENAI_BASE_URL` is a third-party relay whose operator and data handling are not known. Review this before going live with real customers.
- **Getting advice.** This is background, not legal advice. Check your obligations with a privacy professional.
