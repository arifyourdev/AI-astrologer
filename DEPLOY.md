# Deploying Celeste (Docker + GitHub Actions → EC2)

Every push to `main` runs `.github/workflows/deploy.yml`:

1. **test**: builds the image, smoke-tests it (health check, home page, a real chart) and runs the test suite inside it.
2. **publish**: pushes the image to GitHub Container Registry as `ghcr.io/<owner>/<repo>:<commit-sha>` and `:latest`.
3. **deploy**: SSHes into the EC2 server, pulls that image, restarts the `ai-astrologer` container (port 8000, localhost only) and runs Caddy in front of it on ports 80/443 with automatic HTTPS for `https://youngbee.online`.

Pull requests run only the test job.

## One-time setup

### 1. EC2 instance
- Launch **Amazon Linux 2023** on a **t3.micro** (x86) or **t4g.micro** (ARM, a bit cheaper).
  For t4g, set the repo variable `PLATFORM=linux/arm64` (step 3).
- Security group inbound: **SSH 22** (your IP only), **HTTP 80** and **HTTPS 443** (anywhere).
- Attach an **Elastic IP** so the address doesn't change when the instance restarts (the domain points at it).

Install Docker on the instance:
```bash
sudo dnf install -y docker
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
# log out and back in so the group change applies
```

### 2. Deploy SSH key
On your own machine, make a key used only by GitHub Actions:
```bash
ssh-keygen -t ed25519 -f celeste-deploy -N "" -C "github-actions"
```
Append `celeste-deploy.pub` to `~/.ssh/authorized_keys` on the instance.
The private key `celeste-deploy` goes into GitHub (next step). Don't commit it.

### 3. GitHub repo settings
**Settings → Secrets and variables → Actions**

| Secret | Value |
|---|---|
| `EC2_HOST` | Public IP or DNS of the instance |
| `EC2_USER` | `ec2-user` |
| `EC2_SSH_KEY` | Contents of the private key `celeste-deploy` |
| `OPENAI_SECRET_KEY` | Your OpenAI API key |

| Variable (optional) | Default |
|---|---|
| `PLATFORM` | `linux/amd64` (use `linux/arm64` for t4g) |
| `OPENAI_MODEL` | `gpt-6-luna` |
| `RATE_LIMIT_PER_MIN` | `20` (AI chat requests per IP per minute) |
| `FREE_AI_MESSAGES_PER_DAY` | `30` (free AI messages per account in 24 hours) |
| `DOMAIN` | `youngbee.online` |

The deploy job uses the `production` environment. Under **Settings → Environments → production**
you can add required reviewers if you want to approve each deploy by hand.

### 4. Push
```bash
git init -b main
git add .
git commit -m "Dockerize and add CI/CD"
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```
`.gitignore` keeps `.env` and `venv/` out of the repo. Run `git status` before committing to check.

## Create the owner login
On the server, run this with your email and the site's address:
```bash
docker exec ai-astrologer python -m celeste.make_admin you@example.com https://youngbee.online
```
It creates the account if needed and prints a one-time link where you choose the password. Don't share the link.
The owner account works only in the admin, not on the website, so use an email you don't use there.
From then on, log in at `/admin/login`. If you forget the password, run the command again.

The dashboard is a separate app at `/admin`, with its own design. The website doesn't link to it and search engines are told
to skip it, so bookmark it: numbers, users, astrologers, chats, reports, settings and a log of what admins did.
Everyone else is sent to the admin login page. The owner can make other accounts admin from Users. Those admins can run
the site, but can't change the owner, other admins, or who is an admin.

The built-in AI astrologers are only added the first time the site starts. After that, change them in Admin > Astrologers;
editing `celeste/personas.py` has no effect on an existing database.

No emails are sent yet. If someone forgets their password, open their account in Admin > Users, create a password link and
send it to them yourself. It works once.

## Data and backups
Accounts and chats are in a SQLite database in the Docker volume `celeste_data`. It survives deploys, but not the loss
of the server, so copy it somewhere else regularly:
```bash
docker exec ai-astrologer python -c "import sqlite3; sqlite3.connect('/app/data/celeste.db').execute(\"VACUUM INTO '/app/data/backup.db'\")"
docker cp ai-astrologer:/app/data/backup.db ./celeste-$(date +%F).db
docker exec ai-astrologer rm /app/data/backup.db
docker cp ai-astrologer:/app/data/photos ./celeste-photos-$(date +%F)
```
The last line copies astrologers' photos and fails if nobody has uploaded one yet.
Run a single container and a single uvicorn process: live chat connections are kept in memory.

## Run locally
With Python (from the project folder):
```bash
pip install -r requirements.dev.txt
mkdir -p data/geodata
curl -o data/de421.bsp https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp
curl -o data/geodata/cities5000.zip https://download.geonames.org/export/dump/cities5000.zip
curl -o data/geodata/admin1CodesASCII.txt https://download.geonames.org/export/dump/admin1CodesASCII.txt
curl -o data/geodata/countryInfo.txt https://download.geonames.org/export/dump/countryInfo.txt
python -m zipfile -e data/geodata/cities5000.zip data/geodata
python app.py          # http://127.0.0.1:8000
python -m pytest -q    # tests (never call OpenAI)
```
Or with Docker, which downloads that data itself:
```bash
docker build -t celeste .
docker run --rm -p 8000:8000 --env-file .env -v celeste_data:/app/data celeste
```

## Costs to watch
- **OpenAI usage** is the real cost risk. Set a monthly spending limit in your OpenAI account.
- **AWS**: create an AWS Budgets alert (for example $1) so nothing surprises you after the free credits run out.
## Domain and HTTPS
At your domain's DNS provider (Hostinger for youngbee.online), set:

| Type | Name | Value |
|---|---|---|
| A | `@` | the instance's **public** Elastic IP (not the `172.31.x.x` private IP) |
| CNAME | `www` | `youngbee.online` |

Caddy gets a Let's Encrypt certificate on its own once DNS points at the instance and ports 80/443 are open,
and `www` redirects to the bare domain. To use a different domain, set the repo variable `DOMAIN`.
