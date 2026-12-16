#!/bin/bash
# Build ai-plays-online (tested commit) with the screen-only MCP server patch.
# Writes tools/app/ai-plays-online-screen-mcp.jar (not committed).
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$DIR/tools/app/ai-plays-online-src"
COMMIT=266fae4ebf971f13274070f453e860d65b642f5c
JAVA="${JAVA_HOME:-/opt/homebrew/opt/openjdk@21}"
[ -x "$JAVA/bin/java" ] || { echo "Java 21 not found. Set JAVA_HOME."; exit 1; }
if [ ! -d "$SRC/.git" ]; then
  git clone --recursive https://github.com/SamurAI-Official/ai-plays-online "$SRC"
fi
git -C "$SRC" checkout -q "$COMMIT"
git -C "$SRC" submodule update --init --recursive -q
if ! grep -q "class ScreenMcpServer" "$SRC/src/main/kotlin/me/nathanfallet/aiplayspokemon/mcp/ScreenMcpServer.kt" 2>/dev/null; then
  git -C "$SRC" apply "$DIR/patches/screen-mcp.patch"
fi
export JAVA_HOME="$JAVA"
(cd "$SRC" && ./gradlew packageUberJarForCurrentOS -Puniversal --console=plain)
JAR="$(find "$SRC/build/compose/jars" -name "*.jar" | head -1)"
[ -n "$JAR" ] || { echo "Jar not found"; exit 1; }
mkdir -p "$DIR/tools/app"
cp "$JAR" "$DIR/tools/app/ai-plays-online-screen-mcp.jar"
echo "Built $DIR/tools/app/ai-plays-online-screen-mcp.jar"
