#!/usr/bin/env bash
# One-time setup for a fresh Ubuntu or Debian VPS. Run as root:
#   curl -fsSL https://raw.githubusercontent.com/New-Here-Make-This-Place-Your-Own/backend/main/deploy/setup-vps.sh | bash
# or copy this file to the server and run `sudo bash setup-vps.sh`.
#
# It installs Docker, opens only SSH/HTTP/HTTPS in the firewall, creates a
# `deploy` user that GitHub Actions logs in as, and clones the repo to
# /opt/new-here-api. It does not touch secrets: you create .env afterwards.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/New-Here-Make-This-Place-Your-Own/backend.git}"
APP_DIR="${APP_DIR:-/opt/new-here-api}"
DEPLOY_USER="${DEPLOY_USER:-deploy}"

if [[ $EUID -ne 0 ]]; then echo "Run as root (sudo bash $0)" >&2; exit 1; fi

echo "==> Installing base packages"
apt-get update -y
apt-get install -y ca-certificates curl git ufw

if ! command -v docker >/dev/null; then
  echo "==> Installing Docker"
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

echo "==> Firewall: allow SSH, HTTP, HTTPS only"
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  echo "==> Creating user $DEPLOY_USER"
  adduser --disabled-password --gecos "" "$DEPLOY_USER"
fi
usermod -aG docker "$DEPLOY_USER"
install -d -m 700 -o "$DEPLOY_USER" -g "$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh"
touch "/home/$DEPLOY_USER/.ssh/authorized_keys"
chown "$DEPLOY_USER:$DEPLOY_USER" "/home/$DEPLOY_USER/.ssh/authorized_keys"
chmod 600 "/home/$DEPLOY_USER/.ssh/authorized_keys"

if [[ ! -d "$APP_DIR/.git" ]]; then
  echo "==> Cloning $REPO_URL to $APP_DIR"
  git clone "$REPO_URL" "$APP_DIR"
fi
chown -R "$DEPLOY_USER:$DEPLOY_USER" "$APP_DIR"

cat <<MSG

Done. Next steps:
  1. Create $APP_DIR/.env from .env.example and fill in the secrets plus
     API_DOMAIN=api.yourdomain.com   (chmod 600 it, owned by $DEPLOY_USER)
  2. Point an A record for that domain at this server's IP.
  3. As $DEPLOY_USER:  cd $APP_DIR && docker compose up -d --build
  4. Check:  curl https://<API_DOMAIN>/health
  5. For deploy-on-push, add the GitHub Actions public key to
     /home/$DEPLOY_USER/.ssh/authorized_keys (see README).
MSG
