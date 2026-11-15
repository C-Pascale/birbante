#!/bin/bash
# downloader.sh per VibraVid 1.4.x e 1.5.x
# Chiamato da app.py con le variabili: RICERCA, STAGIONE, EPISODI, SITE, STATUS_FILE
#
# Novità rispetto alla versione per 1.3.1:
#  - usa la nuova CLI:  -i <sito> -s <titolo> --item 0 -S <stagione> -E <episodi>
#    (niente più --site / --auto-first / pipe con la stagione e gli episodi su stdin)
#  - il filtro "già presente sul NAS" guarda solo i file VIDEO (prima bastava un .vtt
#    rimasto in cartella per far saltare l'episodio)
#  - dopo il download controlla quali episodi hanno davvero un video e ritenta
#    solo quelli mancanti (fino a MAX_TENTATIVI)
#  - sul NAS copia solo gli episodi che hanno il video (niente .vtt orfani)
#  - se manca qualche episodio lo stato diventa ERRORE (prima diceva COMPLETATO)

ulimit -c 0
export TERM=xterm-256color
export PYTHONUNBUFFERED=1
export PATH=$PATH:/app/bin:/root/.local/bin/binary:/home/appuser/.local/bin/binary

VIBRA_DIR="${VIBRA_DIR:-/app}"
TMP_BASE="${TMP_BASE:-/app}"
TMP_ROOT="$TMP_BASE/temp_work_$$"
# Usa il file di stato passato da app.py (uno per job); se assente, fallback al default
STATUS_FILE="${STATUS_FILE:-/app/status.txt}"
LOG_FILE="${LOG_FILE:-/app/debug.log}"
# Destinazioni sul NAS (sovrascrivibili con variabili d'ambiente):
#   serie TV (StreamingCommunity, Mediaset Infinity e futuri) -> share SerieTv / "Serie Tv"
#   anime (AnimeUnity)                                        -> share SerieTv / "Anime"
#   film                                                      -> share Film / "Carmine"
DEST_SERIE="${DEST_SERIE:-/mnt/SerieTv/Serie Tv}"
DEST_ANIME="${DEST_ANIME:-/mnt/SerieTv/Anime}"
DEST_FILM="${DEST_FILM:-/mnt/Film/Carmine}"
MAX_TENTATIVI="${MAX_TENTATIVI:-3}"

STAGIONE="${STAGIONE:-*}"
EPISODI="${EPISODI:-*}"
SITE="${SITE:-streamingcommunity}"

# ---------------------------------------------------------------- funzioni
pulizia() { cd / 2>/dev/null; rm -rf "$TMP_ROOT"; }
trap pulizia EXIT

# true se in $1 (ricerca ricorsiva) esiste un VIDEO per stagione $2 / episodio $3 (già con zeri)
ha_video() {
    find "$1" -type f \( -iname '*.mkv' -o -iname '*.mp4' -o -iname '*.avi' \) \
        -name "*S${2}E${3}*" 2>/dev/null | grep -q .
}

# "13,14,16-18" -> un numero per riga (senza zeri iniziali)
espandi_episodi() {
    local tok
    for tok in $(echo "$1" | tr ',' ' '); do
        if [[ "$tok" =~ ^([0-9]+)-([0-9]+)$ ]]; then
            seq $((10#${BASH_REMATCH[1]})) $((10#${BASH_REMATCH[2]}))
        elif [[ "$tok" =~ ^[0-9]+$ ]]; then
            echo $((10#$tok))
        fi
    done | sort -un
}

# Lancia VibraVid per l'elenco di episodi $1. L'output va su stdout (letto da app.py
# per il progresso) e nel log. stdbuf -oL evita che il progresso arrivi a blocchi da 4KB.
lancia_download() {
    local eps="$1"
    local args=(-i "$SITE" -s "$RICERCA" --item 0 --close-console true)
    # Lingua scelta nella UI (VV_AUDIO = it / en / all, solo StreamingCommunity). L'audio lo filtra manual.py;
    # i sottotitoli seguono la stessa lingua. Vuoto = come da config di VibraVid (ita|eng).
    case "${VV_AUDIO:-}" in
        it) args+=(-ss "ita") ;;
        en) args+=(-ss "eng") ;;
    esac
    if [ "$SITE" = "animeunity" ]; then
        # AnimeUnity: niente stagione, solo gli episodi
        args+=(-E "$eps")
    else
        args+=(-S "$STAGIONE" -E "$eps")
    fi
    echo "=== $(date '+%F %T') | manual.py ${args[*]}" >> "$LOG_FILE"
    python3 "$VIBRA_DIR/manual.py" "${args[@]}" < /dev/null 2>&1 | stdbuf -oL tee -a "$LOG_FILE"
}

# ---------------------------------------------------------------- 1. cartelle NAS
echo "RICERCA|Controllo archivio NAS per \"$RICERCA\"..." > "$STATUS_FILE"

# Anime -> cartella Anime; altre sorgenti con una stagione -> Serie TV; senza stagione -> Film
if [ "$SITE" = "animeunity" ]; then
    BASE_DEST="$DEST_ANIME"
elif [ "$STAGIONE" != "*" ]; then
    BASE_DEST="$DEST_SERIE"
else
    BASE_DEST="$DEST_FILM"
fi
TITOLO_PULITO=$(echo "$RICERCA" | sed 's/ \[.*\]//g')
DEST_DIR="$BASE_DEST/$TITOLO_PULITO"

# Il controllo "per episodio" ha senso solo per serie con elenco numerico (non AnimeUnity)
CONTROLLO=0
if [ "$STAGIONE" != "*" ] && [ "$SITE" != "animeunity" ] \
   && [[ "$EPISODI" =~ ^[0-9]+(-[0-9]+)?(,[0-9]+(-[0-9]+)?)*$ ]] \
   && [[ "$STAGIONE" =~ ^[0-9]+$ ]]; then
    CONTROLLO=1
    S_PADDED=$(printf "%02d" $((10#$STAGIONE)))
fi

# ---------------------------------------------------------------- 2. salta quello che hai già
if [ "$CONTROLLO" = "1" ]; then
    RICHIESTI=$(espandi_episodi "$EPISODI")
    NUOVI_EP=""
    for ep in $RICHIESTI; do
        EP_PADDED=$(printf "%02d" "$ep")
        if [ -d "$DEST_DIR" ] && ha_video "$DEST_DIR" "$S_PADDED" "$EP_PADDED"; then
            echo "SKIP: L'episodio S${S_PADDED}E${EP_PADDED} è già sul NAS." >> "$LOG_FILE"
        else
            NUOVI_EP="${NUOVI_EP:+$NUOVI_EP,}$ep"
        fi
    done

    if [ -z "$NUOVI_EP" ]; then
        echo "COMPLETATO|Tutti gli episodi selezionati erano già presenti sul NAS!" > "$STATUS_FILE"
        exit 0
    fi
    EPISODI="$NUOVI_EP"
    RICHIESTI=$(espandi_episodi "$EPISODI")
fi

# ---------------------------------------------------------------- 3. download
rm -rf "$TMP_ROOT" && mkdir -p "$TMP_ROOT"
cd "$TMP_ROOT" || exit 1

TENTATIVO=1
DA_SCARICARE="$EPISODI"
MANCANTI=""
while true; do
    echo "SCARICAMENTO|Download in corso... (Episodi: $DA_SCARICARE) [tentativo $TENTATIVO/$MAX_TENTATIVI]" > "$STATUS_FILE"
    lancia_download "$DA_SCARICARE"

    [ "$CONTROLLO" = "1" ] || break

    # Quali episodi richiesti non hanno ancora un video?
    MANCANTI=""
    for ep in $RICHIESTI; do
        EP_PADDED=$(printf "%02d" "$ep")
        ha_video "$TMP_ROOT" "$S_PADDED" "$EP_PADDED" || MANCANTI="${MANCANTI:+$MANCANTI,}$ep"
    done
    [ -z "$MANCANTI" ] && break
    if [ "$TENTATIVO" -ge "$MAX_TENTATIVI" ]; then break; fi

    echo "RETRY: mancano gli episodi $MANCANTI, nuovo tentativo." >> "$LOG_FILE"
    TENTATIVO=$((TENTATIVO + 1))
    DA_SCARICARE="$MANCANTI"
    sleep 5
done

# ---------------------------------------------------------------- 4. spostamento sul NAS
echo "COPIA IN CORSO|Spostamento dei nuovi file sul NAS..." > "$STATUS_FILE"
mkdir -p "$DEST_DIR"

COPIATI=0
if find . -type d -name "S[0-9]*" | grep -q .; then
    # Serie: per ogni VIDEO copia lui e i file dello stesso episodio (sottotitoli ecc.).
    # I sottotitoli di episodi senza video restano fuori. "cp -n" non sovrascrive mai.
    while IFS= read -r -d '' video; do
        dir=$(dirname "$video")
        sdir=$(basename "$dir")
        code=$(basename "$video" | grep -oE 'S[0-9]+E[0-9]+' | head -n 1)
        mkdir -p "$DEST_DIR/$sdir"
        if [ -n "$code" ]; then
            while IFS= read -r -d '' f; do
                cp -n "$f" "$DEST_DIR/$sdir/"
            done < <(find "$dir" -maxdepth 1 -type f -name "*${code}*" -print0)
        else
            cp -n "$video" "$DEST_DIR/$sdir/"
        fi
        COPIATI=$((COPIATI + 1))
    done < <(find . -type f \( -iname '*.mkv' -o -iname '*.mp4' -o -iname '*.avi' \) -path '*/S[0-9]*/*' -print0)
else
    VIDEO_FILE=$(find . -type f \( -name "*.mp4" -o -name "*.mkv" -o -name "*.avi" \) | head -n 1)
    if [ -n "$VIDEO_FILE" ]; then
        cp -rn "$(dirname "$VIDEO_FILE")"/* "$DEST_DIR/"
        COPIATI=1
    fi
fi

if [ "$COPIATI" -eq 0 ]; then
    echo "ERRORE|Nessun file video trovato al termine del download (vedi debug.log)." > "$STATUS_FILE"
    exit 1
fi

if [ -n "$MANCANTI" ]; then
    echo "ERRORE|Scaricati ma incompleti: mancano gli episodi $MANCANTI dopo $TENTATIVO tentativi (vedi debug.log)." > "$STATUS_FILE"
    exit 1
fi

echo "COMPLETATO|Download completato e NAS aggiornato!" > "$STATUS_FILE"
