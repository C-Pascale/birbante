# 26.11.24
# ruff: noqa: E402
#
# manual.py per la UI personalizzata (vibravid-ui):
# = manual.py upstream 1.5.0 + le due patch di progresso (barra e nome episodio).
# Le patch scrivono "pct|speed|size|segments|episodio" in STATUS_FILE + ".pct",
# che app.py legge per la barra di avanzamento.
# In piu': patch lazy per la lista episodi di AnimeUnity (vedi vv_patches.py)
# e la scelta della lingua audio fatta nella UI (variabile VV_AUDIO).

import os
import sys
import traceback

from VibraVid.utils.frozen import fix_ld_library_path

fix_ld_library_path()

# Contenitore mutabile per il nome dell'episodio corrente
_current_episode = [""]


def _patch_bar_manager():
    """
    Intercetta DownloadBarManager.handle_progress_line e scrive il progresso
    su un file dedicato (STATUS_FILE + ".pct") invece che su stdout.
    Formato: "pct|speed|size|segments|episode"
    """
    try:
        from VibraVid.core.ui.bar_manager import DownloadBarManager

        _orig = DownloadBarManager.handle_progress_line
        _pct_file = os.environ.get("STATUS_FILE", "/app/status.txt") + ".pct"

        def _patched(self, parsed):
            _orig(self, parsed)
            if parsed and parsed.get("pct") is not None:
                try:
                    segments = parsed.get("segments") or ""
                    if "/" in segments:
                        seg_done, seg_total = segments.split("/", 1)
                        sd, st = int(seg_done), int(seg_total)
                        pct = round(sd / st * 100, 1) if st > 0 else float(parsed["pct"])
                    else:
                        pct = float(parsed["pct"])

                    line = f"{pct}|{parsed.get('speed') or ''}|{parsed.get('size') or ''}|{segments}|{_current_episode[0]}"
                    with open(_pct_file, "w") as f:
                        f.write(line)
                except Exception:
                    pass

        DownloadBarManager.handle_progress_line = _patched
    except Exception:
        print("[manual.py] ATTENZIONE: patch barra di progresso non applicata", file=sys.stderr)


def _patch_media_downloader():
    """
    Intercetta MediaDownloader.start_download per catturare il nome
    dell'episodio corrente (self.filename) e salvarlo in _current_episode.
    """
    try:
        from VibraVid.core.velora.downloader import MediaDownloader

        _orig_start = MediaDownloader.start_download

        def _patched_start(self, *args, **kwargs):
            try:
                _current_episode[0] = self.filename or ""
            except Exception:
                pass
            return _orig_start(self, *args, **kwargs)

        MediaDownloader.start_download = _patched_start
    except Exception:
        print("[manual.py] ATTENZIONE: patch nome episodio non applicata", file=sys.stderr)


def _patch_animeunity_episodes():
    """
    AnimeUnity con numerazione assoluta (es. episodi 25-26): upstream chiede gli episodi
    con un intervallo troppo corto, riceve una lista vuota e termina senza scaricare.
    La correzione sta in vv_patches.py e viene applicata al momento dell'import.
    """
    try:
        from vv_patches import install_animeunity_episodes_patch

        install_animeunity_episodes_patch()
    except Exception:
        print("[manual.py] ATTENZIONE: patch episodi AnimeUnity non applicata", file=sys.stderr)


def _apply_audio_choice():
    """
    Lingua dell'audio scelta nella UI (variabile VV_AUDIO: it / en / all; vuota = come da config).
    Da riga di comando (-sa) VibraVid filtra solo le tracce del catalogo gia' scelto; la scelta "con piano"
    tra i cataloghi (es. StreamingCommunity italiano / inglese) la fa invece il filtro audio del
    context_tracker, quello che usa anche la GUI di VibraVid. Qui lo si imposta come fa la GUI.
    Una lingua non disponibile fa fallire l'episodio con un errore chiaro, senza ripiegare su un'altra.
    """
    choice = os.environ.get("VV_AUDIO", "").strip().lower()
    if not choice:
        return
    filters = {"it": "it", "en": "en", "all": "it|en"}
    if choice not in filters:
        print(f"[manual.py] ERRORE: lingua audio non valida: {choice!r} (valide: it, en, all)", file=sys.stderr)
        sys.exit(1)
    try:
        from VibraVid.core.ui.tracker import context_tracker

        context_tracker.audio_filter = filters[choice]
    except Exception as e:
        print(f"[manual.py] ERRORE: scelta della lingua audio non applicata: {e}", file=sys.stderr)
        sys.exit(1)


_patch_bar_manager()
_patch_media_downloader()
_patch_animeunity_episodes()
_apply_audio_choice()

# Dalla 1.5.0 upstream avvia tutto con VibraVid.cli.bootstrap.main (gestisce gia' errori e Ctrl+C)
from VibraVid.cli.bootstrap import main

if __name__ == "__main__":
    main()
