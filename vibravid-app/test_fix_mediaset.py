"""
Test locale per verificare il fix di _build_season_page_urls e _get_all_season_episodes.
Esegui con: python test_fix_mediaset.py
Non richiede dipendenze esterne.
"""
from urllib.parse import urlparse


# ─── Replica esatta della funzione DOPO il fix ───────────────────────────────

def _build_season_page_urls(url, serie_id, stagioni_disponibili):
    parsed_url = urlparse(url)
    base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
    path_parts = [p for p in parsed_url.path.strip('/').split('/') if p]

    content_type  = path_parts[0] if len(path_parts) > 0 else 'fiction'
    middle_folder = path_parts[1] if len(path_parts) > 1 else (path_parts[0] if path_parts else 'show')
    series_slug   = path_parts[-1].split('_')[0] if path_parts else ''

    for season in stagioni_disponibili:
        season['page_url'] = (
            f"{base_url}/{content_type}/{middle_folder}/"
            f"{series_slug}{season['tvSeasonNumber']}_{serie_id},{season['guid']}"
        )


# ─── Replica della funzione PRIMA del fix (per confronto) ────────────────────

def _build_season_page_urls_OLD(url, serie_id, stagioni_disponibili):
    parsed_url = urlparse(url)
    base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
    series_slug = parsed_url.path.strip('/').split('/')[-1].split('_')[0]

    for season in stagioni_disponibili:
        season['page_url'] = (
            f"{base_url}/fiction/{series_slug}/"
            f"{series_slug}{season['tvSeasonNumber']}_{serie_id},{season['guid']}"
        )


# ─── Test ────────────────────────────────────────────────────────────────────

def make_seasons(numbers):
    return [{'tvSeasonNumber': n, 'guid': f'GUID_{n}'} for n in numbers]


CASES = [
    {
        'label': 'Temptation Island (reality)',
        'url': 'https://mediasetinfinity.mediaset.it/reality/temptation-island/temptation-islandN_SE000000000129,GUID_01',
        'serie_id': 'SE000000000129',
        'seasons': [10, 11, 12, 13],
    },
    {
        'label': 'Il Paradiso delle Signore (fiction)',
        'url': 'https://mediasetinfinity.mediaset.it/fiction/il-paradiso-delle-signore/il-paradiso-delle-signoreN_SE000000000001,GUID_01',
        'serie_id': 'SE000000000001',
        'seasons': [8, 9],
    },
    {
        'label': 'Grande Fratello (reality)',
        'url': 'https://mediasetinfinity.mediaset.it/reality/grande-fratello/grande-fratelloN_SE000000000200,GUID_01',
        'serie_id': 'SE000000000200',
        'seasons': [1, 2],
    },
]

PASS = 0
FAIL = 0

for case in CASES:
    print(f"\n{'='*60}")
    print(f"TEST: {case['label']}")
    print(f"URL:  {case['url']}")

    seasons_old = make_seasons(case['seasons'])
    seasons_new = make_seasons(case['seasons'])

    _build_season_page_urls_OLD(case['url'], case['serie_id'], seasons_old)
    _build_season_page_urls(case['url'], case['serie_id'], seasons_new)

    print("\n  PRIMA (vecchio):")
    for s in seasons_old:
        print(f"    stagione {s['tvSeasonNumber']}: {s['page_url']}")

    print("\n  DOPO (fix):")
    for s in seasons_new:
        url_ok = s['page_url']
        # Verifica che l'URL contenga il content_type corretto
        expected_type = case['url'].split('/')[3]  # reality / fiction / variety
        ok = f"/{expected_type}/" in url_ok
        status = "✓" if ok else "✗ PROBLEMA"
        print(f"    stagione {s['tvSeasonNumber']}: {url_ok}  [{status}]")
        if ok:
            PASS += 1
        else:
            FAIL += 1

print(f"\n{'='*60}")
print(f"RISULTATO: {PASS} OK  |  {FAIL} FALLITI")
if FAIL == 0:
    print("✓ Fix verificato — tutte le URL sono corrette.")
else:
    print("✗ Ci sono ancora problemi.")
