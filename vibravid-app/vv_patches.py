"""
Patch a runtime per VibraVid, applicate da manual.py SENZA modificare i file upstream
(cosi' gli aggiornamenti di VibraVid restano un semplice copia-incolla).

1) AnimeUnity: lista episodi vuota per gli anime con numerazione assoluta
   --------------------------------------------------------------------
   ScrapeSerieAnime._fetch_all_episodes chiede gli episodi al sito a blocchi
   "start_range..end_range" e limita end_range al numero totale di episodi dichiarato
   dal sito. Ma il sito filtra per NUMERO di episodio, non per posizione: una stagione
   che parte dal 25 (es. "Ranma 1/2 (2024) 3") ha episodes_count = 2 e episodi 25 e 26,
   quindi la richiesta 0..2 torna vuota, il conteggio diventa None e VibraVid termina
   senza scaricare nulla (e senza errori).
   Qui chiediamo sempre blocchi da 120 numeri e ci fermiamo appena abbiamo raccolto
   tutti gli episodi dichiarati (o, se il totale e' sconosciuto, al primo blocco parziale).
"""

import importlib.abc
import importlib.util
import logging
import sys

logger = logging.getLogger("vv_patches")

_TARGET_MODULE = "VibraVid.services.animeunity.scrapper"
_CHUNK = 120        # ampiezza di ogni richiesta (come upstream)
_MAX_START = 2400   # oltre questo numero di episodio non si cerca (20 richieste al massimo)


def fetch_all_episodes(self, client_factory=None):
    """Sostituto di ScrapeSerieAnime._fetch_all_episodes (stesso contratto: riempie self.episodes_cache)."""
    if client_factory is None:
        from VibraVid.utils.http_client import create_client as client_factory

    try:
        with client_factory(headers=self.headers) as client:
            response = client.get(f"{self.url}/info_api/{self.media_id}/")
        response.raise_for_status()
        try:
            declared = int(response.json().get("episodes_count") or 0)
        except (TypeError, ValueError):
            declared = 0

        episodes, seen, start = [], set(), 0
        while start <= _MAX_START:
            end = start + _CHUNK - 1
            with client_factory(headers=self.headers) as client:
                response = client.get(
                    f"{self.url}/info_api/{self.media_id}/1",
                    params={"start_range": start, "end_range": end},
                )
            response.raise_for_status()
            chunk = response.json().get("episodes", []) or []

            for ep in chunk:
                key = (ep.get("id"), ep.get("number"))
                if key not in seen:
                    seen.add(key)
                    episodes.append(ep)

            if declared and len(episodes) >= declared:
                break
            if not declared and chunk and len(chunk) < _CHUNK:
                break
            start = end + 1

        self.episodes_cache = episodes
    except Exception as e:
        logger.error(f"Error fetching all episodes: {e}")
        self.episodes_cache = None


class _AnimeUnityPatchFinder(importlib.abc.MetaPathFinder):
    """Applica la patch subito dopo l'import (lazy) del modulo scrapper di AnimeUnity."""

    _busy = False

    def find_spec(self, fullname, path, target=None):
        if fullname != _TARGET_MODULE or self._busy:
            return None
        self._busy = True
        try:
            spec = importlib.util.find_spec(fullname)
        finally:
            self._busy = False
        if spec is None or spec.loader is None:
            return None

        loader = spec.loader
        original_exec = loader.exec_module

        def exec_module(module):
            original_exec(module)
            try:
                module.ScrapeSerieAnime._fetch_all_episodes = fetch_all_episodes
            except Exception:
                print("[vv_patches] ATTENZIONE: patch episodi AnimeUnity non applicata", file=sys.stderr)

        loader.exec_module = exec_module
        return spec


def install_animeunity_episodes_patch():
    if not any(isinstance(f, _AnimeUnityPatchFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AnimeUnityPatchFinder())
