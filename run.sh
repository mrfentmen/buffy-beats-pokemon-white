#!/bin/bash
# Disabled Pokémon White launcher. Emulator startup is blocked during offline reader work.
# Historical usage: ./run.sh /path/to/white.nds
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$DIR/tools/java/Contents/Home/bin/java" ]; then
  JAVA="$DIR/tools/java/Contents/Home/bin/java"
elif [ -x /opt/homebrew/opt/openjdk@21/bin/java ]; then
  JAVA=/opt/homebrew/opt/openjdk@21/bin/java
else
  JAVA=java
fi
JAR="$DIR/tools/app/ai-plays-online-screen-mcp.jar"
ROM="${1:-$POKEMON_ROM}"
if [ -z "$ROM" ]; then
  echo "No ROM path. Use: ./run.sh /path/to/white.nds"
  exit 1
fi
if [ ! -f "$ROM" ]; then
  echo "ROM not found: $ROM"
  exit 1
fi
if [ ! -f "$JAR" ]; then
  echo "Patched jar missing: $JAR. Run tools/build_app.sh first."
  exit 1
fi
# shortcut: remove this guard only with fresh explicit bounded live authorization and jar verification.
echo "WHITE_LAUNCH_BLOCKED: autonomous emulator launch is disabled" >&2
exit 1
# Install the Pokemon White profile and walkthrough the app reads at startup.
# games.json is only copied when absent so local overrides are never overwritten.
DATA_DIR="${AI_PLAYS_ONLINE_DATA_DIR:-$HOME/.ai-plays-online}"
mkdir -p "$DATA_DIR/walkthroughs"
[ -f "$DATA_DIR/games.json" ] || cp "$DIR/harness/games.json" "$DATA_DIR/games.json"
cp "$DIR/harness/walkthroughs/pokemon-white.json" "$DATA_DIR/walkthroughs/pokemon-white.json"
export DECISION_BACKEND=mcp
export MCP_PORT="${MCP_PORT:-3333}"
# JAVA_OPTS is optional (for example: JAVA_OPTS="-Duser.home=/tmp/test-home").
exec "$JAVA" ${JAVA_OPTS:-} -jar "$JAR" "$ROM"
