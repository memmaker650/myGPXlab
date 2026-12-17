#!/bin/bash
# Genera el instalador .dmg de macOS de una versión a partir de su tag.
#
# Uso:
#   ./scripts/release.sh v0.2            # build del tag v0.2 → dist/myGPXlab-0.2.0.dmg
#   ./scripts/release.sh v0.2 --dry-run  # solo muestra lo que haría
#
# Opciones:
#   --dry-run            Comprueba el tag y la versión y prepara la copia, sin compilar.
#   --skip-tests         No pasa los tests antes de empaquetar.
#   --identity "<id>"    Firma con esa identidad de Apple ("Developer ID Application: …")
#                        y notariza. Sin ella se firma "ad hoc" (vale para uso propio).
#   --force              Sobrescribe el .dmg si ya existe en dist/.
#   --install            Además, instala la app en /Applications (sustituye la que haya)
#                        y pide a macOS que refresque su icono.
#   --keep               No borra la copia de trabajo temporal al terminar (para depurar).
#
# Qué hace:
#   1. Saca el número de versión del tag: v0.2 → 0.2.0, v1.3.1 → 1.3.1.
#   2. Crea una copia del repositorio en ese tag (git worktree) en una carpeta
#      temporal. Así se empaqueta exactamente lo que hay en el tag, aunque tengas
#      cambios sin commitear, y tu carpeta de trabajo no se toca.
#   3. En esa copia pone la versión en pyproject.toml.
#   4. Pasa los tests, y compila y empaqueta con Briefcase. Todo se crea desde cero
#      en la copia, así que el código, los recursos y el icono son los del tag.
#   5. Comprueba que el icono empaquetado es el del tag, y avisa si el SVG del icono
#      se cambió después de generar los iconos (falta ./icons/build_icons.sh).
#   6. Deja el resultado en dist/myGPXlab-<versión>.dmg del proyecto.
#
# Si tras instalar una versión nueva el Finder o el Dock siguen mostrando el
# icono antiguo, es la caché de iconos de macOS: --install la refresca.
#
# No hace commits ni cambia el pyproject.toml de tu carpeta de trabajo: si quieres
# que el repositorio refleje la versión, cámbiala allí y haz el commit antes del tag.
set -euo pipefail

APP_NAME="myGPXlab"
PYTHON="${PYTHON:-python3}"

usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
fail() { echo "❌ $*" >&2; exit 1; }
step() { echo; echo "▶ $*"; }

TAG=""
DRY_RUN=0
SKIP_TESTS=0
IDENTITY=""
FORCE=0
INSTALL=0
KEEP=0
INSTALL_DIR="${INSTALL_DIR:-/Applications}"
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage 0 ;;
    --dry-run) DRY_RUN=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    --identity) shift; [ $# -gt 0 ] || fail "--identity necesita un valor"; IDENTITY="$1" ;;
    --force) FORCE=1 ;;
    --install) INSTALL=1 ;;
    --keep) KEEP=1 ;;
    -*) fail "Opción desconocida: $1 (usa --help)" ;;
    *) [ -z "$TAG" ] || fail "Solo se admite un tag"; TAG="$1" ;;
  esac
  shift
done
[ -n "$TAG" ] || usage 1

# --- 1. Versión a partir del tag ---------------------------------------------
if [[ ! "$TAG" =~ ^v?([0-9]+)\.([0-9]+)(\.([0-9]+))?$ ]]; then
  fail "El tag «$TAG» no tiene forma de versión (ejemplos: v0.2, v1.3.1)"
fi
VERSION="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[4]:-0}"

REPO="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || fail "No estoy dentro del repositorio git"
cd "$REPO"
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || fail "No existe el tag «$TAG» (git tag -l para verlos)"
COMMIT="$(git rev-list -n 1 "$TAG")"

DMG="$REPO/dist/$APP_NAME-$VERSION.dmg"
if [ -e "$DMG" ] && [ "$FORCE" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  fail "Ya existe $DMG (usa --force para sobrescribirlo)"
fi

echo "Tag:      $TAG  (commit ${COMMIT:0:7})"
echo "Versión:  $VERSION"
echo "Firma:    ${IDENTITY:-ad hoc (sin notarizar)}"
echo "Destino:  $DMG"

# --- 2. Copia del repositorio en el tag ---------------------------------------
WORK="$(mktemp -d "${TMPDIR:-/tmp}/$APP_NAME-release.XXXXXX")"
cleanup() {
  cd "$REPO"  # salir de la copia antes de borrarla
  if [ "$KEEP" -eq 1 ]; then
    echo "Copia de trabajo conservada en $WORK/src (git worktree remove --force $WORK/src)"
  else
    git -C "$REPO" worktree remove --force "$WORK/src" >/dev/null 2>&1 || true
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT

step "Preparando una copia del tag $TAG"
git worktree add --detach --quiet "$WORK/src" "$TAG"
cd "$WORK/src"

# Icono: los .icns/.png se generan a mano desde el SVG (icons/build_icons.sh).
# Si el SVG tiene un commit posterior al del .icns, el icono empaquetado está viejo.
SVG_TIME="$(git log -1 --format=%ct -- icons/mygpxlab.svg 2>/dev/null || echo 0)"
ICNS_TIME="$(git log -1 --format=%ct -- icons/mygpxlab.icns 2>/dev/null || echo 0)"
if [ "${SVG_TIME:-0}" -gt "${ICNS_TIME:-0}" ]; then
  echo "⚠️  icons/mygpxlab.svg se cambió después de generar los iconos en este tag:"
  echo "    la app llevará el icono anterior. Ejecuta ./icons/build_icons.sh, haz commit"
  echo "    de icons/ y src/myGPXlab/resources/ y vuelve a crear el tag."
fi

# --- 3. Versión en pyproject.toml ---------------------------------------------
step "Poniendo version = \"$VERSION\" en pyproject.toml"
grep -q '^version = ' pyproject.toml || fail "pyproject.toml no tiene una línea «version = …»"
sed -i '' -E "s/^version = \".*\"$/version = \"$VERSION\"/" pyproject.toml
grep '^version = ' pyproject.toml

if [ "$DRY_RUN" -eq 1 ]; then
  step "Simulación: aquí se pasarían los tests y se ejecutaría Briefcase:"
  [ "$SKIP_TESTS" -eq 1 ] || echo "   $PYTHON -m pytest -q tests"
  echo "   $PYTHON -m briefcase create macOS"
  echo "   $PYTHON -m briefcase build macOS"
  if [ -n "$IDENTITY" ]; then
    echo "   $PYTHON -m briefcase package macOS --identity \"$IDENTITY\""
  else
    echo "   $PYTHON -m briefcase package macOS --adhoc-sign"
  fi
  echo "   → $DMG"
  [ "$INSTALL" -eq 0 ] || echo "   → instalar en $INSTALL_DIR/$APP_NAME.app"
  exit 0
fi

# --- 4. Tests y empaquetado ---------------------------------------------------
if [ "$SKIP_TESTS" -eq 0 ]; then
  step "Pasando los tests"
  PYTHONPATH=src "$PYTHON" -m pytest -q tests
fi

step "Creando la app con Briefcase (la primera vez tarda: descarga el soporte de Python)"
"$PYTHON" -m briefcase create macOS --no-input

step "Compilando"
"$PYTHON" -m briefcase build macOS --no-input

step "Empaquetando el .dmg"
if [ -n "$IDENTITY" ]; then
  "$PYTHON" -m briefcase package macOS --no-input --identity "$IDENTITY"
else
  "$PYTHON" -m briefcase package macOS --no-input --adhoc-sign
fi

# --- 5. Comprobar el icono ------------------------------------------------------
APP_BUNDLE="$WORK/src/build/$APP_NAME/macos/app/$APP_NAME.app"
[ -d "$APP_BUNDLE" ] || fail "No encuentro la app compilada en $APP_BUNDLE"
PACKED_ICON="$APP_BUNDLE/Contents/Resources/$APP_NAME.icns"
if ! cmp -s "$PACKED_ICON" "$WORK/src/icons/mygpxlab.icns"; then
  fail "El icono empaquetado no coincide con icons/mygpxlab.icns del tag"
fi
echo "✔ Icono empaquetado = icons/mygpxlab.icns del tag"
PACKED_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP_BUNDLE/Contents/Info.plist")"
[ "$PACKED_VERSION" = "$VERSION" ] || fail "La app dice ser la versión $PACKED_VERSION, no $VERSION"
echo "✔ Versión de la app = $PACKED_VERSION"

# --- 6. Resultado -------------------------------------------------------------
BUILT="$WORK/src/dist/$APP_NAME-$VERSION.dmg"
[ -f "$BUILT" ] || fail "Briefcase no ha generado $BUILT (contenido de dist/: $(ls "$WORK/src/dist" 2>/dev/null))"
mkdir -p "$REPO/dist"
cp -f "$BUILT" "$DMG"

# --- 7. Instalar (opcional) ---------------------------------------------------
if [ "$INSTALL" -eq 1 ]; then
  TARGET="$INSTALL_DIR/$APP_NAME.app"
  step "Instalando en $TARGET"
  if pgrep -xq "$APP_NAME"; then
    fail "$APP_NAME está abierta: ciérrala y vuelve a ejecutar con --install"
  fi
  rm -rf "$TARGET"
  ditto "$APP_BUNDLE" "$TARGET"
  # macOS guarda los iconos en caché por app: se le avisa de que ha cambiado.
  touch "$TARGET"
  "$LSREGISTER" -f "$TARGET" >/dev/null 2>&1 || true
  echo "✔ Instalada la versión $VERSION. Si el Dock aún muestra el icono antiguo: killall Dock"
fi

step "Listo"
ls -lh "$DMG"
