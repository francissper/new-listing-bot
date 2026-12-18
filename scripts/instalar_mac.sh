#!/bin/bash
# Instala el bot como servicio de tu usuario en macOS (arranca solo y se reinicia si se cae).
set -e
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.newlistingbot.plist"
PY="$(command -v python3)"

if [ -z "$PY" ]; then
  echo "No encuentro python3. Instálalo con:  xcode-select --install"
  exit 1
fi
"$PY" -c 'import sys; assert sys.version_info >= (3, 9), "Necesitas Python 3.9 o más nuevo"'

# macOS no deja que un servicio en segundo plano lea Documentos, Escritorio, Descargas
# ni iCloud Drive: el bot se caería con "No module named nlbot".
case "$DIR" in
  "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
    echo "La carpeta del bot está en $DIR"
    echo "macOS no deja que el bot lea esa carpeta cuando arranca solo."
    echo "Muévela a tu carpeta personal y vuelve a instalar:"
    echo "   mv \"$DIR\" ~/new-listing-bot && cd ~/new-listing-bot && bash scripts/instalar_mac.sh"
    exit 1;;
esac

cd "$DIR"
[ -f config.json ] || cp config.example.json config.json
mkdir -p logs registro

echo "Probando las reglas..."
"$PY" -m unittest discover -s tests -q

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.newlistingbot</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-m</string><string>nlbot</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONPATH</key><string>$DIR</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DIR/logs/launchd.out</string>
  <key>StandardErrorPath</key><string>$DIR/logs/launchd.err</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
: > logs/launchd.err
launchctl load "$PLIST"

echo "Comprobando que el servicio arrancó..."
sleep 8
# el bot escribe su log normal en stderr: solo cuentan los errores de verdad
if grep -qE "Traceback|Error|No module|Operation not permitted" logs/launchd.err || ! launchctl list | grep -q "com.newlistingbot"; then
  echo "ERROR: el servicio no arrancó bien. Últimas líneas de logs/launchd.err:"
  tail -5 logs/launchd.err
  exit 1
fi
if ! launchctl list | awk '$3=="com.newlistingbot" && $1!="-" {ok=1} END {exit !ok}'; then
  echo "ERROR: el servicio está instalado pero no está corriendo (launchctl list com.newlistingbot)."
  exit 1
fi

echo
echo "Listo: el bot está corriendo y arrancará solo cada vez que inicies sesión."
echo "Contratos programados ahora:"
"$PY" -m nlbot --proximos || true
echo
echo "Ver lo que hace:   tail -f \"$DIR/logs/bot.log\""
echo "Detenerlo:         bash \"$DIR/scripts/desinstalar_mac.sh\""
echo
echo "IMPORTANTE (energía): para que la Mac despierte sola de lunes a viernes a las 03:50"
echo "(los lotes abren ~04:30) y vuelva a dormirse cuando termina el lote, corre una vez:"
echo "   sudo pmset repeat wakeorpoweron MTWRF 03:50:00"
echo "Déjala enchufada, con la tapa abierta y con tu sesión iniciada."
echo "Comprobar el horario:   pmset -g sched"
