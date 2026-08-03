"""
Applica i 3 fix al scrapper Mediaset Infinity di VibraVid.
Esegui con: python apply_mediaset_fix.py
dalla root del progetto VibraVid (dove c'è la cartella VibraVid/).
"""
import sys
import os

TARGET = os.path.join("VibraVid", "services", "mediasetinfinity", "scrapper.py")

if not os.path.exists(TARGET):
    print(f"ERRORE: file non trovato: {TARGET}")
    print("Assicurati di eseguire questo script dalla root del progetto VibraVid.")
    sys.exit(1)

with open(TARGET, "r", encoding="utf-8") as f:
    src = f.read()

original = src
fixes_applied = 0

# ─── FIX 1: _build_season_page_urls — content_type dinamico ─────────────────
OLD1 = '''    def _build_season_page_urls(self, stagioni_disponibili):
        """Build season page URLs"""
        parsed_url = urlparse(self.url)
        base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
        series_slug = parsed_url.path.strip('/').split('/')[-1].split('_')[0]

        for season in stagioni_disponibili:
            page_url = f"{base_url}/fiction/{series_slug}/{series_slug}{season['tvSeasonNumber']}_{self.serie_id},{season['guid']}"
            season['page_url'] = page_url'''

NEW1 = '''    def _build_season_page_urls(self, stagioni_disponibili):
        """Build season page URLs"""
        parsed_url = urlparse(self.url)
        base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
        path_parts = [p for p in parsed_url.path.strip('/').split('/') if p]

        # Extract content type (fiction, reality, variety, etc.) from the original URL
        content_type = path_parts[0] if len(path_parts) > 0 else 'fiction'
        # Middle folder: show base name (e.g. 'temptation-island', not 'temptation-islandN')
        middle_folder = path_parts[1] if len(path_parts) > 1 else (path_parts[0] if path_parts else 'show')
        # Series slug from last path component, up to the underscore (e.g. 'temptation-islandN')
        series_slug = path_parts[-1].split('_')[0] if path_parts else ''

        for season in stagioni_disponibili:
            page_url = f"{base_url}/{content_type}/{middle_folder}/{series_slug}{season['tvSeasonNumber']}_{self.serie_id},{season['guid']}"
            season['page_url'] = page_url'''

if OLD1 in src:
    src = src.replace(OLD1, NEW1, 1)
    fixes_applied += 1
    print("✓ Fix 1 applicato: _build_season_page_urls (content_type dinamico)")
else:
    print("⚠ Fix 1: pattern non trovato — già applicato o versione diversa")

# ─── FIX 2: _get_all_season_episodes — protezione media None ─────────────────
OLD2 = '''                episode = Episode(
                    id=entry.get('guid'),
                    name=entry.get('title'),
                    url=entry.get('media')[0].get('publicUrl'),'''

NEW2 = '''                media = entry.get('media') or []
                episode = Episode(
                    id=entry.get('guid'),
                    name=entry.get('title'),
                    url=media[0].get('publicUrl', '') if media else '','''

if OLD2 in src:
    src = src.replace(OLD2, NEW2, 1)
    fixes_applied += 1
    print("✓ Fix 2 applicato: _get_all_season_episodes (protezione media None)")
else:
    print("⚠ Fix 2: pattern non trovato — già applicato o versione diversa")

# ─── FIX 3: collect_season Step 7 — fallback diretto all'API feed ────────────
OLD3 = '''                if 'categories' in season:
                    for category in season['categories']:
                        if any(w.lower() in category['name'].lower() for w in self.BAD_WORDS):
                            continue
                        print(f"Processing category: {category['name']} for season {season['tvSeasonNumber']}")
                        episodes = self._get_season_episodes(season, category['sb'], category['name'])

                        existing_ids = {ep.id for ep in season['episodes']}
                        for ep in episodes:
                            if ep.id not in existing_ids:
                                season['episodes'].append(ep)
                                existing_ids.add(ep.id)'''

NEW3 = '''                if 'categories' in season:
                    for category in season['categories']:
                        if any(w.lower() in category['name'].lower() for w in self.BAD_WORDS):
                            continue
                        print(f"Processing category: {category['name']} for season {season['tvSeasonNumber']}")
                        episodes = self._get_season_episodes(season, category['sb'], category['name'])

                        existing_ids = {ep.id for ep in season['episodes']}
                        for ep in episodes:
                            if ep.id not in existing_ids:
                                season['episodes'].append(ep)
                                existing_ids.add(ep.id)
                else:
                    # No carousel categories found on the season page (HTML structure changed
                    # or page redirected). Fall back to the programs feed API directly,
                    # which only needs the tvSeasonId — no HTML scraping required.
                    print(f"No carousel categories for season {season['tvSeasonNumber']}, using direct feed API fallback...")
                    episodes = self._get_all_season_episodes(season)
                    season['episodes'] = episodes
                    print(f"Feed API fallback: {len(episodes)} episodes for season {season['tvSeasonNumber']}")'''

if OLD3 in src:
    src = src.replace(OLD3, NEW3, 1)
    fixes_applied += 1
    print("✓ Fix 3 applicato: collect_season fallback diretto API feed")
else:
    print("⚠ Fix 3: pattern non trovato — già applicato o versione diversa")

# ─── Scrittura ───────────────────────────────────────────────────────────────
if src != original:
    with open(TARGET, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"\n✓ {fixes_applied}/3 fix applicati e salvati in {TARGET}")
else:
    print("\n— Nessuna modifica necessaria, il file è già aggiornato.")
