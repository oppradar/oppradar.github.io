#!/bin/sh
# Rebuild assets/scene.js from scene/scene.js. Needs Node; nothing here runs in the collector.
# Usage: sh scene/build.sh  (from the repository root)
set -e
tmp=$(mktemp -d)
cp scene/scene.js "$tmp/scene.js"
(cd "$tmp" && npm init -y >/dev/null && npm install --silent --no-audit --no-fund three@0.187.0 esbuild@0.28 >/dev/null &&
  npx esbuild scene.js --bundle --format=esm --minify --target=es2020 --legal-comments=none \
    --banner:js="/* Radar hero scene. Includes three.js r187 (MIT, see three-LICENSE.txt). Source: scene/scene.js */" --outfile=out.js)
cp "$tmp/out.js" assets/scene.js
cp "$tmp/node_modules/three/LICENSE" assets/three-LICENSE.txt
rm -rf "$tmp"
echo "Built assets/scene.js"
