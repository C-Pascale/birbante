"""
Controllo di compatibilita' delle modifiche locali con la versione di VibraVid installata.
Non scarica nulla e non usa la rete. Uso (dalla cartella dell'app):  python vv_selftest.py
Esce con 0 se tutto e' a posto, 1 se qualcosa non torna (e dice cosa).
Lo usa anche lo script di aggiornamento automatico (vibravid-update) prima di cambiare container.
"""
import importlib
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
problems = []


def check(name, fn):
    try:
        fn()
        print(f"  ok      {name}")
    except Exception as e:
        problems.append(name)
        print(f"  ERRORE  {name}: {e}")


def t_manual():
    # manual.py applica le patch (barra, nome episodio) quando viene importato
    manual = importlib.import_module("manual")
    from VibraVid.core.ui.bar_manager import DownloadBarManager
    from VibraVid.core.velora.downloader import MediaDownloader
    assert DownloadBarManager.handle_progress_line.__name__ == "_patched", "patch barra non applicata"
    assert MediaDownloader.start_download.__name__ == "_patched_start", "patch nome episodio non applicata"
    assert hasattr(manual, "main"), "manual.py non trova VibraVid.cli.bootstrap.main"


def t_signatures():  # va eseguita PRIMA di t_manual: dopo, il metodo e' gia' quello della patch
    from VibraVid.core.ui.bar_manager import DownloadBarManager
    params = list(inspect.signature(DownloadBarManager.handle_progress_line).parameters)
    assert len(params) == 2, f"handle_progress_line ora ha parametri {params} (la patch ne aspetta uno solo)"


def t_audio():
    from VibraVid.core.ui.tracker import context_tracker
    assert hasattr(context_tracker, "audio_filter"), "context_tracker.audio_filter non esiste piu'"
    context_tracker.audio_filter = "it|en"
    assert context_tracker.audio_filter == "it|en", "audio_filter non si puo' impostare"
    context_tracker.audio_filter = None


def t_site_constants():
    from VibraVid.services._base import site_constants
    cls = type(site_constants)
    for attr in ("FULL_URL",):
        assert attr in dir(cls), f"site_constants.{attr} non esiste piu'"
    assert "SITE_NAME" in dir(cls), "site_constants.SITE_NAME non esiste piu' (usato da search_json/get_episodes)"


def t_animeunity():
    from VibraVid.services.animeunity.scrapper import ScrapeSerieAnime
    assert callable(getattr(ScrapeSerieAnime, "_fetch_all_episodes", None)), "ScrapeSerieAnime._fetch_all_episodes non esiste piu'"


def t_scripts():
    importlib.import_module("search_json")
    importlib.import_module("get_episodes")


def t_config():
    import tomllib
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "Conf", "config.toml"), "rb") as f:
        cfg = tomllib.load(f)
    assert "fetch_domain_online" in cfg.get("DEFAULT", {}), "chiave DEFAULT.fetch_domain_online non c'e' piu' in config.toml"


print("Controllo modifiche locali:")
for name, fn in [
    ("firma di handle_progress_line", t_signatures),
    ("patch barra di progresso e nome episodio (manual.py)", t_manual),
    ("scelta lingua audio (context_tracker.audio_filter)", t_audio),
    ("site_constants (search_json.py / get_episodes.py)", t_site_constants),
    ("scrapper AnimeUnity (get_episodes.py)", t_animeunity),
    ("import di search_json.py e get_episodes.py", t_scripts),
    ("config.toml: fetch_domain_online", t_config),
]:
    check(name, fn)

if problems:
    print(f"\nPROBLEMI: {len(problems)} controllo/i falliti.")
    sys.exit(1)
print("\nTutto compatibile.")
