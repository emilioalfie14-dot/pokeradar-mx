#!/bin/bash
# PokéRadar MX — instala la COMPRA ASISTIDA en tu Mac. Doble clic para correrlo.
# Necesitas Google Chrome instalado. Si macOS pide instalar "herramientas de desarrollo" (git/python), acepta.
set -e
DIR="$HOME/pokeradar"
echo "== Instalando PokéRadar (compra asistida) en $DIR"
if ! command -v python3 >/dev/null; then echo "Instala Python 3 desde https://www.python.org/downloads/ y vuelve a correr esto."; read -r; exit 1; fi
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull -q; else git clone --depth 1 https://github.com/emilioalfie14-dot/pokeradar-mx "$DIR"; fi
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt" playwright
if ! grep -q NTFY_TOPIC "$DIR/.env" 2>/dev/null; then
  read -r -p "Pega tu tema de ntfy (el mismo del servidor) y Enter: " T
  echo "NTFY_TOPIC=$T" >> "$DIR/.env"
fi
cat > "$HOME/Desktop/PokeRadar Comprador.command" <<EOS
#!/bin/bash
cd "$DIR" && git pull -q 2>/dev/null; "$DIR/.venv/bin/python" -m pokeradar comprador
EOS
chmod +x "$HOME/Desktop/PokeRadar Comprador.command"
echo
echo "== Se abrirá Chrome con un perfil de PokéRadar. Inicia sesión en Walmart, Liverpool y Gameplanet"
echo "   (y deja guardadas tu dirección y tarjeta en cada una). Luego vuelve aquí y presiona Enter."
cd "$DIR" && "$DIR/.venv/bin/python" -m pokeradar comprador --login
echo
echo "✅ Listo. Para activarlo: doble clic en 'PokeRadar Comprador' en tu Escritorio y déjalo abierto."
read -r -p "Enter para cerrar"
