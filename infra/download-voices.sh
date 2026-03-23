#!/bin/bash
# Download all Piper female voice models to /opt/max/tts/
# Run on the Pi: bash /opt/max/download-voices.sh

DEST="/opt/max/tts"
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"

mkdir -p "$DEST"

download() {
    local family="$1" lang="$2" name="$3" quality="$4"
    local key="${lang}-${name}-${quality}"
    local url="${BASE}/${family}/${lang}/${name}/${quality}/${key}"

    if [ -f "$DEST/${key}.onnx" ]; then
        echo "  skip  ${key} (already exists)"
        return
    fi

    echo "  fetch ${key}..."
    wget -q -O "$DEST/${key}.onnx"      "${url}.onnx"      || { echo "  FAIL  ${key}.onnx"; return 1; }
    wget -q -O "$DEST/${key}.onnx.json" "${url}.onnx.json"  || { echo "  FAIL  ${key}.onnx.json"; return 1; }
    echo "  ok    ${key}"
}

echo "Downloading Piper female voice models to ${DEST}/"
echo ""

echo "── English ──"
download en en_GB cori high              # British female (default)
download en en_US lessac high            # US female, pro narrator

echo "── Spanish ──"
download es es_ES sharvard medium        # Spain female
download es es_AR daniela high           # Argentine female

echo "── French ──"
download fr fr_FR siwis medium           # French female

echo "── Italian ──"
download it it_IT paola medium           # Italian female

echo "── German ──"
download de de_DE kerstin low            # German female

echo "── Chinese ──"
download zh zh_CN huayan medium          # Mandarin female

echo "── Russian ──"
download ru ru_RU irina medium           # Russian female

echo "── Ukrainian ──"
download uk uk_UA lada x_low             # Ukrainian female

echo "── Polish ──"
download pl pl_PL gosia medium           # Polish female

echo "── Greek ──"
download el el_GR rapunzelina medium     # Greek female

echo "── Dutch ──"
download nl nl_BE nathalie medium        # Dutch female

echo "── Swedish ──"
download sv sv_SE lisa medium            # Swedish female

echo "── Hungarian ──"
download hu hu_HU anna medium            # Hungarian female

echo "── Catalan ──"
download ca ca_ES upc_ona medium         # Catalan female

echo "── Hindi ──"
download hi hi_IN priyamvada medium      # Hindi female

echo ""
echo "Done. $(ls "$DEST"/*.onnx 2>/dev/null | wc -l) voice models in ${DEST}/"
