#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Run this installer with sudo." >&2
  exit 1
fi
if [[ ! -f pyproject.toml || ! -d src/pigion ]]; then
  echo "Run from the root of the cloned Pigion repository." >&2
  exit 1
fi

install -d -o pigion -g pigion /opt/pigion /var/lib/pigion 2>/dev/null || {
  useradd --system --home-dir /opt/pigion --shell /usr/sbin/nologin pigion
  install -d -o pigion -g pigion /opt/pigion /var/lib/pigion
}
cp -a . /opt/pigion/
python3 -m venv /opt/pigion/.venv
/opt/pigion/.venv/bin/pip install --upgrade pip
/opt/pigion/.venv/bin/pip install /opt/pigion
chown -R pigion:pigion /opt/pigion /var/lib/pigion
install -m 0644 deploy/pigion.service /etc/systemd/system/pigion.service

if [[ ! -f /etc/pigion.env ]]; then
  install -m 0600 /dev/null /etc/pigion.env
  api_key="$(openssl rand -hex 32)"
  {
    echo "PIGION_API_KEY=${api_key}"
    echo "GEMINI_API_KEY=REPLACE_ME"
    echo "PIGION_GEMINI_MODEL=gemini-2.5-flash-lite"
    echo "PIGION_DATABASE_PATH=/var/lib/pigion/pigion.db"
    echo "PIGION_HOST=0.0.0.0"
    echo "PIGION_PORT=8787"
    echo "PIGION_TIMEZONE=Europe/Belgrade"
  } >> /etc/pigion.env
  echo "Created /etc/pigion.env. Add your Gemini API key before starting the service."
fi

systemctl daemon-reload
systemctl enable pigion.service
echo "Then run: sudo systemctl start pigion && sudo systemctl status pigion"

