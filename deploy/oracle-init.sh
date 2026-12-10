#!/bin/bash
# ============================================================================================
#  PokéRadar MX — instalación automática del CARRIL RÁPIDO en un servidor (Oracle Cloud / Ubuntu)
#
#  Cómo usarlo: al crear la instancia en Oracle Cloud, en "Show advanced options" → "Management"
#  → "Initialization script" → "Paste cloud-init script", pega TODO este archivo y llena las 3
#  líneas de abajo. El servidor se instala solo en ~5 minutos y te manda un mensaje a Telegram.
#
#  Se actualiza solo: cada 15 min baja los cambios del repositorio (por ejemplo, si cambias
#  config/wanted.yaml en GitHub) y se reinicia.
# ============================================================================================
TELEGRAM_BOT_TOKEN="PEGA_AQUI_EL_TOKEN_DE_TU_BOT"
TELEGRAM_CHAT_ID="PEGA_AQUI_TU_CHAT_ID"
NTFY_TOPIC="PEGA_AQUI_TU_TEMA_NTFY"
# --------------------------------------------------------------------------------------------
set -eux
REPO=https://github.com/emilioalfie14-dot/pokeradar-mx
DIR=/opt/pokeradar

timedatectl set-timezone America/Mexico_City || true
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y git python3 python3-venv python3-pip

# 1 GB de RAM (instancia gratis AMD): un poco de swap para que pip no se quede sin memoria
if [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id -u pokeradar >/dev/null 2>&1 || useradd -r -m -d /home/pokeradar -s /usr/sbin/nologin pokeradar
[ -d "$DIR/.git" ] || git clone --depth 1 "$REPO" "$DIR"
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install --upgrade pip
"$DIR/.venv/bin/pip" install -r "$DIR/requirements.txt"

# Si no pusiste el chat id: se toma del último mensaje que le hayas mandado a tu bot (mándale "hola" antes)
if [[ "$TELEGRAM_CHAT_ID" == PEGA* || -z "$TELEGRAM_CHAT_ID" ]]; then
  TELEGRAM_CHAT_ID=$(python3 - "$TELEGRAM_BOT_TOKEN" <<'PY' || true
import json, sys, urllib.request
d = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{sys.argv[1]}/getUpdates", timeout=20))
ids = [u.get("message", u.get("channel_post", {})).get("chat", {}).get("id") for u in d.get("result", [])]
ids = [i for i in ids if i]
print(ids[-1] if ids else "")
PY
)
fi

cat > "$DIR/.env" <<EOF
TELEGRAM_BOT_TOKEN=$TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID=$TELEGRAM_CHAT_ID
NTFY_TOPIC=$NTFY_TOPIC
EOF
chmod 600 "$DIR/.env"
mkdir -p "$DIR/data"
chown -R pokeradar:pokeradar "$DIR"

cat > /etc/systemd/system/pokeradar-fastlane.service <<EOF
[Unit]
Description=PokeRadar MX - carril rapido LOS QUIERO
After=network-online.target
Wants=network-online.target

[Service]
User=pokeradar
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python -m pokeradar fastlane
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# Auto-actualización desde GitHub cada 15 minutos
cat > /usr/local/bin/pokeradar-update <<EOF
#!/bin/bash
cd $DIR || exit 0
OLD=\$(sudo -u pokeradar git rev-parse HEAD)
sudo -u pokeradar git fetch --depth 1 origin main -q && sudo -u pokeradar git reset --hard origin/main -q
NEW=\$(sudo -u pokeradar git rev-parse HEAD)
if [ "\$OLD" != "\$NEW" ]; then
  sudo -u pokeradar $DIR/.venv/bin/pip install -q -r $DIR/requirements.txt
  systemctl restart pokeradar-fastlane
fi
EOF
chmod +x /usr/local/bin/pokeradar-update
cat > /etc/systemd/system/pokeradar-update.service <<EOF
[Unit]
Description=PokeRadar MX - actualizar desde GitHub
[Service]
Type=oneshot
ExecStart=/usr/local/bin/pokeradar-update
EOF
cat > /etc/systemd/system/pokeradar-update.timer <<EOF
[Unit]
Description=PokeRadar MX - actualizar cada 15 min
[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now pokeradar-fastlane.service pokeradar-update.timer
echo "PokeRadar instalado"
