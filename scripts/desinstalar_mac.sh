#!/bin/bash
# Detiene el bot y quita el servicio. No borra el registro ni la configuración.
PLIST="$HOME/Library/LaunchAgents/com.newlistingbot.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "Bot detenido. Tu registro sigue en la carpeta registro/."
