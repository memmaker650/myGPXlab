#!/bin/zsh
# Genera todos los iconos de la app a partir de icons/mygpxlab.svg.
#
# Necesita Inkscape (/Applications/Inkscape.app), ImageMagick (magick) e
# iconutil (viene con macOS). Uso:  ./icons/build_icons.sh
#
# Resultado (lo que Briefcase busca):
#   icons/mygpxlab.icns              macOS
#   icons/mygpxlab.ico               Windows
#   icons/mygpxlab-<n>.png           Linux / web (con esquinas redondeadas)
#   icons/ios/mygpxlab-<n>.png       iOS (cuadrado a sangre y sin transparencia:
#                                    iOS redondea las esquinas por su cuenta)
set -euo pipefail

HERE="${0:A:h}"
SVG="$HERE/mygpxlab.svg"
INKSCAPE="/Applications/Inkscape.app/Contents/MacOS/inkscape"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

render() {  # render <svg> <tamaño> <salida.png>
  "$INKSCAPE" "$1" --export-type=png --export-filename="$3" -w "$2" -h "$2" >/dev/null 2>&1
}

# --- macOS / Linux / Windows: icono con esquinas redondeadas ---------------
for n in 16 32 48 64 128 256 512 1024; do
  render "$SVG" $n "$HERE/mygpxlab-$n.png"
done

ICONSET="$TMP/mygpxlab.iconset"
mkdir -p "$ICONSET"
for n in 16 32 128 256 512; do
  cp "$HERE/mygpxlab-$n.png" "$ICONSET/icon_${n}x${n}.png"
  cp "$HERE/mygpxlab-$((n * 2)).png" "$ICONSET/icon_${n}x${n}@2x.png"
done
iconutil -c icns "$ICONSET" -o "$HERE/mygpxlab.icns"

magick "$HERE"/mygpxlab-{16,32,48,64,128,256}.png "$HERE/mygpxlab.ico"

# Icono que usa Toga al lanzar la app sin empaquetar (python -m / briefcase dev).
mkdir -p "$HERE/../src/myGPXlab/resources"
cp "$HERE/mygpxlab-512.png" "$HERE/../src/myGPXlab/resources/mygpxlab.png"

# --- iOS: solo el cuerpo del icono, cuadrado y opaco -------------------------
IOS_SVG="$TMP/mygpxlab-ios.svg"
sed -e 's|viewBox="0 0 1024 1024"|viewBox="100 100 824 824"|' \
    -e 's|rx="185" ry="185"|rx="0" ry="0"|' \
    -e '/id="outer-shadow"/d' \
    "$SVG" > "$IOS_SVG"
mkdir -p "$HERE/ios"
for n in 20 29 40 58 60 76 80 87 120 152 167 180 640 1024; do
  render "$IOS_SVG" $n "$TMP/ios-$n.png"
  # Sin canal alfa: App Store rechaza iconos con transparencia.
  magick "$TMP/ios-$n.png" -background white -alpha remove -alpha off "$HERE/ios/mygpxlab-$n.png"
done

echo "Iconos generados en $HERE"
