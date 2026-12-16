#!/bin/bash
# Doppelklick im Finder startet den Stream-Deck-Server.
cd "$(dirname "$0")" || exit 1
if [ ! -d .venv ]; then
  echo "Erster Start: richte Python-Umgebung ein ..."
  python3 -m venv .venv || { echo "python3 fehlt. Bitte 'xcode-select --install' ausfuehren."; read -r; exit 1; }
  .venv/bin/pip install --upgrade pip >/dev/null
fi
.venv/bin/pip install -q -r requirements.txt || { echo "Installation fehlgeschlagen."; read -r; exit 1; }
exec .venv/bin/python server.py
