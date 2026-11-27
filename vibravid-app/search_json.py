import sys, json, os, contextlib, importlib
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def _cover(item):
    """URL della copertina del titolo, '' se il sito non ne fornisce una.
    Gli Entries di VibraVid hanno gia' il campo `image` (streamingcommunity, animeunity,
    mediasetinfinity lo valorizzano) e la property `poster`: qui lo leggiamo soltanto,
    cosi' il codice in VibraVid/ resta quello originale."""
    try:
        if isinstance(item, dict):
            url = item.get('image') or item.get('poster_url')
        else:
            url = getattr(item, 'poster', None) or getattr(item, 'image', None)
        url = str(url or '').strip()
    except Exception:
        return ''
    if url.startswith('//'):
        url = 'https:' + url
    return url if url.startswith(('http://', 'https://')) else ''

def search_and_return_json(query, site="streamingcommunity"):
    results_list = []
    try:
        with open(os.devnull, 'w') as devnull:
            with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                from VibraVid.services._base import site_constants
                SiteConstantClass = type(site_constants)
                SiteConstantClass.SITE_NAME = property(lambda self: site)
                module = importlib.import_module(f"VibraVid.services.{site}")
                title_search = module.title_search
                entries_manager = module.entries_manager
                if hasattr(entries_manager, 'clear'): entries_manager.clear()
                title_search(query)
        try:
            base_url = str(site_constants.FULL_URL).rstrip('/')
        except:
            base_url = "https://streamingcommunity.at" if site == "streamingcommunity" else "https://animeunity.so"
        items = []
        if hasattr(entries_manager, 'entries'): items = entries_manager.entries
        elif hasattr(entries_manager, '_entries'): items = entries_manager._entries
        else:
            for key, value in vars(entries_manager).items():
                if isinstance(value, list) and len(value) > 0:
                    items = value; break
        for item in items:
            if isinstance(item, dict):
                item_id = str(item.get('id') or '0')
                name = str(item.get('name') or item.get('title') or 'Sconosciuto')
                slug = str(item.get('slug') or name.replace(' ', '-').lower())
                y_raw = item.get('year')
                ep_raw = item.get('episodes_count')
                lang = str(item.get('provider_language') or 'IT').upper()
                item_type = str(item.get('type') or 'tv').lower()
                item_url = item.get('url')
            else:
                item_id = str(getattr(item, 'id', '0') or '0')
                name = str(getattr(item, 'name', None) or getattr(item, 'title', None) or 'Sconosciuto')
                slug = str(getattr(item, 'slug', None) or name.replace(' ', '-').lower())
                y_raw = getattr(item, 'year', None)
                ep_raw = getattr(item, 'episodes_count', None)
                lang = str(getattr(item, 'provider_language', None) or 'IT').upper()
                item_type = str(getattr(item, 'type', None) or 'tv').lower()
                item_url = getattr(item, 'url', None)
            # --- L'AMMORTIZZATORE ---
            # Se l'anno è vuoto (None), metti un trattino
            year = str(y_raw) if y_raw is not None else '-'
            # Se il conteggio episodi è vuoto o sballato, metti 0 senza crashare
            try: ep_count = int(ep_raw)
            except: ep_count = 0
            if site == "animeunity":
                # Dalla 1.5.1 l'URL dell'entry e' ".../anime/<id>" senza slug: la UI vuole ".../anime/<id>-<slug>"
                direct_url = f"{base_url}/anime/{item_id}-{slug}"
                lang = "IT"
                item_type = "tv"
            elif item_url and str(item_url).startswith('http'):
                # The site's own search (e.g. mediasetinfinity) already returned a
                # complete, correct URL on the Entries object — use it as-is instead
                # of guessing a "/titles/id-slug" pattern that only matches
                # streamingcommunity/animeunity and silently falls back to the wrong
                # domain (animeunity.so) for every other site.
                direct_url = str(item_url)
            else:
                direct_url = f"{base_url}/titles/{item_id}-{slug}"
            results_list.append({"title": f"{name} [{lang}]", "year": year, "type": item_type, "url": direct_url, "episodes_count": ep_count, "image": _cover(item)})
        print(json.dumps(results_list))
    except Exception as e:
        print(json.dumps([{"error": f"Errore interno: {str(e)}"}]))
if __name__ == "__main__":
    if len(sys.argv) > 1:
        search_and_return_json(sys.argv[1], os.environ.get('VIBRA_SITE', 'streamingcommunity'))
    else:
        print(json.dumps([{"error": "Nessuna query"}]))
