# 26.11.24
import os
import json

# Contenitore mutabile per il nome dell'episodio corrente
_current_episode = ['']


def _patch_bar_manager():
    """
    Intercepta handle_progress_line in DownloadBarManager e scrive il progresso
    su un file dedicato (STATUS_FILE + ".pct") invece che su stdout.
    Formato: "pct|speed|size|segments|episode"
    """
    try:
        from VibraVid.core.ui.bar_manager import DownloadBarManager
        _orig = DownloadBarManager.handle_progress_line
        _pct_file = os.environ.get('STATUS_FILE', '/app/status.txt') + '.pct'

        def _patched(self, parsed):
            _orig(self, parsed)
            if parsed and parsed.get('pct') is not None:
                try:
                    segments = parsed.get('segments') or ''
                    if '/' in segments:
                        seg_done, seg_total = segments.split('/', 1)
                        sd, st = int(seg_done), int(seg_total)
                        pct = round(sd / st * 100, 1) if st > 0 else float(parsed['pct'])
                    else:
                        pct = float(parsed['pct'])

                    line = f"{pct}|{parsed.get('speed') or ''}|{parsed.get('size') or ''}|{segments}|{_current_episode[0]}"
                    with open(_pct_file, 'w') as f:
                        f.write(line)
                except Exception:
                    pass

        DownloadBarManager.handle_progress_line = _patched
    except Exception:
        pass


def _patch_media_downloader():
    """
    Intercepta MediaDownloader.start_download per catturare il nome
    dell'episodio corrente (self.filename) e salvarlo in _current_episode.
    """
    try:
        from VibraVid.core.velora.downloader import MediaDownloader
        _orig_start = MediaDownloader.start_download

        def _patched_start(self, *args, **kwargs):
            try:
                _current_episode[0] = self.filename or ''
            except Exception:
                pass
            return _orig_start(self, *args, **kwargs)

        MediaDownloader.start_download = _patched_start
    except Exception:
        pass


_patch_bar_manager()
_patch_media_downloader()

from VibraVid.cli.run import main
main()