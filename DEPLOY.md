# Deploying Celeste (Docker + GitHub Actions → EC2)

Every push to `main` runs `.github/workflows/deploy.yml`:

1. **test**: builds the image and smoke-tests it (health check, home page, rejects injected `system` messages).
2. **publish**: pushes the image to GitHub Container Registry as `ghcr.io/<owner>/<repo>:<commit-sha>` and `:latest`.
3. **deploy**: SSHes into the EC2 server, pulls that image, restarts the app container (port 8000, localhost only) and runs Caddy in front of it on ports 80/443 with automatic HTTPS for `https://youngbee.online`.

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
| `RATE_LIMIT_PER_MIN` | `20` (chat requests per IP per minute) |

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

## Run the container locally
```bash
docker build -t celeste .
docker run --rm -p 8000:8000 --env-file .env celeste
# open http://127.0.0.1:8000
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
