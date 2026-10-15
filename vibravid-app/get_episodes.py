import sys, json, os, contextlib, importlib
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def _episode_names(episodes):
    """Best-effort extraction of episode display names/titles, in episode-number order.
    Works with Episode objects (attribute access) or plain dicts (key access)."""
    def _get(ep, key, default=None):
        if isinstance(ep, dict):
            return ep.get(key, default)
        return getattr(ep, key, default)
    try:
        episodes = sorted(episodes, key=lambda ep: _get(ep, 'number', 0) or 0)
    except Exception:
        pass
    names = []
    for ep in episodes:
        name = _get(ep, 'name') or _get(ep, 'title')
        names.append(str(name) if name else "")
    return names

def _anime_payload(episodes):
    """Payload per la UI da una lista episodi AnimeUnity.
    Se TUTTI i numeri sono interi restituisce anche "numbers" (es. [25, 26]): la UI li mostra
    cosi' come sono e li manda a VibraVid, che li abbina al numero reale dell'episodio
    (le stagioni con numerazione assoluta non partono da 1). Con numeri non interi
    (6.5, 12-13...) niente "numbers": la UI ricade sulla numerazione 1..N per posizione."""
    numbers = []
    for ep in episodes or []:
        raw = str(ep.get('number', '')).strip() if isinstance(ep, dict) else ''
        if not raw.isdigit():
            return {"season": 1, "episodes_count": len(episodes or []), "episodes": []}
        numbers.append(int(raw))
    numbers = sorted(set(numbers))
    return {"season": 1, "episodes_count": len(numbers), "numbers": numbers, "episodes": []}

def fetch_tv_info(media_id, slug, site="streamingcommunity"):
    try:
        # Everything that can print to stdout — including module imports, which can
        # trigger network calls (e.g. fetching a domain list from GitHub) that log
        # diagnostic lines on failure/fallback — must happen inside a redirect block.
        # Those stray lines used to land in stdout BEFORE the final JSON, breaking
        # json.loads() in app.py with "Expecting value: line 1 column 1 (char 0)".
        with open(os.devnull, 'w') as devnull:
            with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                from VibraVid.services._base import site_constants
                SiteConstantClass = type(site_constants)
                SiteConstantClass.SITE_NAME = property(lambda self: site)

        if site == "animeunity":
            # Niente ricerca: basta l'id. Usiamo la lista episodi corretta di vv_patches
            # (upstream, con numerazione assoluta, restituisce una lista vuota).
            with open(os.devnull, 'w') as devnull:
                with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                    from VibraVid.services.animeunity.scrapper import ScrapeSerieAnime
                    import vv_patches
                    scraper = ScrapeSerieAnime(str(site_constants.FULL_URL).rstrip('/'))
                    scraper.setup(None, int(media_id), slug)
                    vv_patches.fetch_all_episodes(scraper)
            if scraper.episodes_cache is None:
                raise Exception("Elenco episodi AnimeUnity non disponibile")
            print(json.dumps([_anime_payload(scraper.episodes_cache)]))
            return

        if site == "mediasetinfinity":
            show_url = str(media_id)
            if not show_url.startswith("http"):
                show_url = f"https://mediasetinfinity.mediaset.it{show_url}"
            with open(os.devnull, 'w') as devnull:
                with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                    from VibraVid.services.mediasetinfinity.scrapper import GetSerieInfo
                    scraper = GetSerieInfo(show_url)
                    scraper.collect_season()
                    data = []
                    for season in scraper.seasons_manager.seasons:
                        episodes = scraper.getEpisodeSeasons(season.number)
                        data.append({"season": season.number, "episodes_count": len(episodes), "episodes": _episode_names(episodes)})
                    scraper.close()
            print(json.dumps(data))
            return

        with open(os.devnull, 'w') as devnull:
            with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                module = importlib.import_module(f"VibraVid.services.{site}")
                title_search = module.title_search
                title_search(str(slug).replace('-', ' '))
        try:
            base_url = str(site_constants.FULL_URL).rstrip('/')
        except:
            base_url = "https://streamingcommunity.at" if site == "streamingcommunity" else "https://animeunity.so"
        if site == "streamingcommunity":
            from VibraVid.utils.http_client import create_client, get_headers
            from bs4 import BeautifulSoup
            client = create_client(headers=get_headers())
            url = f"{base_url}/it/titles/{media_id}-{slug}"
            res = client.get(url)
            if res.status_code == 405:
                url = f"{base_url}/titles/{media_id}-{slug}"
                res = client.get(url)
            res.raise_for_status()
            soup = BeautifulSoup(res.text, "html.parser")
            app_div = soup.find("div", {"id": "app"})
            if not app_div: raise Exception("Blocco Cloudflare")
            data_page = json.loads(app_div.get("data-page"))
            version = data_page.get('version')
            seasons = data_page.get("props", {}).get("title", {}).get("seasons", [])
            results = []
            for s in seasons:
                s_num = s.get('number')
                season_url = f"{base_url}/it/titles/{media_id}-{slug}/season-{s_num}"
                headers = get_headers(); headers.update({'x-inertia': 'true', 'x-inertia-version': str(version)})
                s_res = client.get(season_url, headers=headers)
                if s_res.status_code == 405:
                    season_url = f"{base_url}/titles/{media_id}-{slug}/season-{s_num}"
                    s_res = client.get(season_url, headers=headers)
                s_res.raise_for_status()
                episodes = s_res.json().get('props', {}).get('loadedSeason', {}).get('episodes', [])
                results.append({"season": s_num, "episodes_count": len(episodes), "episodes": _episode_names(episodes)})
            print(json.dumps(results))
        else:
            with open(os.devnull, 'w') as devnull:
                with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                    scrapper_module = importlib.import_module(f"VibraVid.services.{site}.scrapper")
            ScraperClass = None
            for name in dir(scrapper_module):
                if "Info" in name:
                    ScraperClass = getattr(scrapper_module, name); break
            if not ScraperClass: raise Exception(f"Estrattore non trovato per {site}")
            from VibraVid.utils.http_client import get_userAgent
            with open(os.devnull, 'w') as devnull:
                with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                    scraper = ScraperClass(url=base_url, media_id=int(media_id), series_name=slug)
                    scraper.headers = {'user-agent': get_userAgent()}
                    scraper.collect_info_title()
                    data = []
                    if hasattr(scraper, 'seasons_manager'):
                        for season in scraper.seasons_manager.seasons:
                            episodes = scraper.getEpisodeSeasons(season.number)
                            data.append({"season": season.number, "episodes_count": len(episodes), "episodes": _episode_names(episodes)})
                    else:
                        data.append({"season": 1, "episodes_count": 24})
            print(json.dumps(data))
    except Exception as e:
        print(json.dumps([{"error": f"Errore interno: {str(e)}"}]))
if __name__ == "__main__":
    if len(sys.argv) > 2:
        fetch_tv_info(sys.argv[1], sys.argv[2], os.environ.get('VIBRA_SITE', 'streamingcommunity'))
    else:
        print(json.dumps([{"error": "Parametri mancanti"}]))
