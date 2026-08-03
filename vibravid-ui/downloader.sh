#!/bin/bash
ulimit -c 0
export TERM=xterm-256color
export PYTHONUNBUFFERED=1
export PATH=$PATH:/app/bin:/root/.local/bin/binary

VIBRA_DIR="/app"
TMP_ROOT="/app/temp_work_$$"
# Usa il file di stato passato da app.py (uno per job); se assente, fallback al default
STATUS_FILE="${STATUS_FILE:-/app/status.txt}"
LOG_FILE="/app/debug.log"

STAGIONE="${STAGIONE:-*}"
EPISODI="${EPISODI:-*}"
SITE="${SITE:-streamingcommunity}"

echo "RICERCA|Controllo archivio NAS per \"$RICERCA\"..." > "$STATUS_FILE"

# 1. SETUP CARTELLE NAS (Se c'è una stagione è una Serie/Anime, altrimenti Film)
if [ "$STAGIONE" != "*" ]; then
    BASE_DEST="/mnt/SerieTv/StreamingCommunity"
else
    BASE_DEST="/mnt/Film/Carmine"
fi
TITOLO_PULITO=$(echo "$RICERCA" | sed 's/ \[.*\]//g')
DEST_DIR="$BASE_DEST/$TITOLO_PULITO"

# 2. FILTRO EPISODI INTELLIGENTE (Salta quello che hai già!)
if [ "$STAGIONE" != "*" ] && [ "$EPISODI" != "*" ]; then
    EP_ARRAY=$(echo "$EPISODI" | tr ',' ' ')
    NUOVI_EP=""
    S_PADDED=$(printf "%02d" "$STAGIONE")

    for ep in $EP_ARRAY; do
        EP_PADDED=$(printf "%02d" "$ep")
        # Cerca sul NAS se esiste già un file video tipo "S01E01"
        if [ -d "$DEST_DIR" ] && find "$DEST_DIR" -type f -name "*S${S_PADDED}E${EP_PADDED}*" 2>/dev/null | grep -q .; then
            echo "SKIP: L'episodio S${S_PADDED}E${EP_PADDED} è già sul NAS." >> "$LOG_FILE"
        else
            # L'episodio manca, aggiungiamolo alla lista dei download!
            if [ -z "$NUOVI_EP" ]; then NUOVI_EP="$ep"
            else NUOVI_EP="$NUOVI_EP,$ep"; fi
        fi
    done

    # Se non c'è più nessun episodio da scaricare, chiudi all'istante
    if [ -z "$NUOVI_EP" ]; then
        echo "COMPLETATO|Tutti gli episodi selezionati erano già presenti sul NAS!" > "$STATUS_FILE"
        exit 0
    fi

    # Aggiorna la lista di download con solo quelli mancanti
    EPISODI="$NUOVI_EP"
fi

# 3. CREAZIONE AMBIENTE E DOWNLOAD REALE
rm -rf "$TMP_ROOT" && mkdir -p "$TMP_ROOT"
cd "$TMP_ROOT" || exit

echo "SCARICAMENTO|Download in corso... (Episodi: $EPISODI)" > "$STATUS_FILE"

mkfifo "$TMP_ROOT/input_pipe"
(
    if [ "$SITE" == "animeunity" ]; then
        # AnimeUnity: chiede solo gli episodi, NON la stagione
        echo "$EPISODI"
    else
        # SC / Mediaset Infinity / altri: chiede prima la stagione, poi gli episodi
        echo "$STAGIONE"
        echo "$EPISODI"
    fi
    while true; do sleep 3600; done
) > "$TMP_ROOT/input_pipe" &
FEEDER_PID=$!

# Lanciamo il demone collegato al tubo intelligente.
# L'output va su stdout (catturato da app.py per il progresso yt-dlp)
# e contemporaneamente nel log file tramite tee.
# stdbuf -oL forza tee a essere line-buffered sul pipe verso app.py,
# altrimenti i dati VIBRAVID_PROGRESS vengono bufferizzati a blocchi (4KB)
# e arrivano tutti in una volta solo a fine download.
python3 "$VIBRA_DIR/manual.py" --site "$SITE" --search "$RICERCA" --auto-first < "$TMP_ROOT/input_pipe" 2>&1 | stdbuf -oL tee -a "$LOG_FILE"

kill $FEEDER_PID 2>/dev/null
rm -f "$TMP_ROOT/input_pipe"

# 4. SPOSTAMENTO SICURO SUL NAS
echo "COPIA IN CORSO|Spostamento dei nuovi file sul NAS..." > "$STATUS_FILE"
mkdir -p "$DEST_DIR"

if find . -type d -name "S[0-9]*" | grep -q .; then
    find . -type d -name "S[0-9]*" | while IFS= read -r s_dir; do
        # Il parametro "-n" impedisce TASSATIVAMENTE di sovrascrivere file esistenti
        cp -rn "$s_dir" "$DEST_DIR/"
    done
else
    VIDEO_FILE=$(find . -type f \( -name "*.mp4" -o -name "*.mkv" -o -name "*.avi" \) | head -n 1)
    if [ -n "$VIDEO_FILE" ]; then
        cp -rn "$(dirname "$VIDEO_FILE")"/* "$DEST_DIR/"
    else
        echo "ERRORE|Nessun file video trovato al termine del download." > "$STATUS_FILE"
        exit 1
    fi
fi

# Pulizia tracce
cd /
rm -rf "$TMP_ROOT"
echo "COMPLETATO|Download completato e NAS aggiornato!" > "$STATUS_FILE"
