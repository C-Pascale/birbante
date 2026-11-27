from flask import Flask, render_template, request, jsonify, Response, url_for
import subprocess, os, json, requests, re, threading, time, uuid
import hashlib, ipaddress, socket
from urllib.parse import urlparse, urlunparse, urljoin

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__,
            template_folder=os.path.join(BASE_DIR, 'templates'),
            static_folder=os.path.join(BASE_DIR, 'static'))

# Login: tutta la logica e' in auth.py. Da qui in poi ogni route richiede la sessione
# (tranne /login, il suo stile e /healthz).
import sys
if BASE_DIR not in sys.path:      # auth.py sta accanto ad app.py anche se l'app e' avviata da un'altra cartella
    sys.path.insert(0, BASE_DIR)
from auth import init_auth
init_auth(app)
DOMAINS_FILE = "/app/Conf/domains.json"
STATUS_DIR = "/tmp/vibravid_status"
os.makedirs(STATUS_DIR, exist_ok=True)

# -------------------------------------------------------
# Job store: job_id -> dict con phase, percent, speed, eta
# -------------------------------------------------------
jobs = {}
job_procs = {}   # job_id -> subprocess.Popen (separato perché non è JSON-serializzabile)
jobs_lock = threading.Lock()

# -------------------------------------------------------
# Interfaccia: HTML in templates/, stile in static/css/, logica in static/js/
# -------------------------------------------------------
def _portal_url():
    """Indirizzo del portale "Casa" (variabile VV_PORTAL_URL): se c'è, in alto compare il tasto per tornarci."""
    u = (os.environ.get('VV_PORTAL_URL') or '').strip()
    return u if u.startswith(('http://', 'https://')) else ''


_VERSION_FILE = os.path.join(os.path.dirname(os.path.dirname(DOMAINS_FILE)), "VibraVid", "utils", "upload", "version.py")
_version_cache = {}


def _vibravid_version():
    """Versione di VibraVid che sta girando (letta da VibraVid/utils/upload/version.py; vuota se non si legge)."""
    try:
        mtime = os.path.getmtime(_VERSION_FILE)
        if _version_cache.get("mtime") != mtime:
            with open(_VERSION_FILE, encoding="utf-8") as f:
                m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', f.read(), re.M)
            _version_cache.update(mtime=mtime, value=m.group(1) if m else "")
        return _version_cache.get("value", "")
    except OSError:
        return ""


@app.context_processor
def inject_asset():
    """asset('css/base.css') -> /static/css/base.css?v=<data modifica>: il browser
    ricarica il file solo quando cambia, senza cache vecchie dopo un aggiornamento."""
    def asset(path):
        try:
            v = int(os.path.getmtime(os.path.join(app.static_folder, path)))
        except OSError:
            v = 0
        return url_for('static', filename=path) + '?v=' + str(v)
    return dict(asset=asset, portal_url=_portal_url(), vv_version=_vibravid_version())


# -------------------------------------------------------
# Dominio dei siti (domains.json)
#  - la ricerca automatica parte solo (1) quando premi "Cerca in automatico", sempre, oppure
#    (2) quando una ricerca di titoli non da' risultati; niente controlli periodici
#  - nel caso (2), se il dominio e' stato cambiato a mano da meno di 10 minuti, non parte
# -------------------------------------------------------
CONF_DIR = os.path.dirname(DOMAINS_FILE)
CONFIG_FILE = os.path.join(CONF_DIR, "config.toml")                              # config di VibraVid (dalla 1.5.0 e' TOML)
LEGACY_CONFIG_FILE = os.path.join(CONF_DIR, "config.json")                       # config delle versioni 1.4.x e precedenti
DOMAIN_STATE_FILE = os.environ.get("VV_DOMAIN_STATE") or os.path.join(CONF_DIR, "ui_domain_state.json")
MANUAL_COOLDOWN = 10 * 60                                                        # secondi

# Pagina con i link ufficiali. Piu' indirizzi separati da virgola in VV_SC_LINK_PAGES: si prova nell'ordine.
LINK_PAGES = [u.strip() for u in (os.environ.get("VV_SC_LINK_PAGES") or "https://www.streaming-community.day").split(",")
              if u.strip().startswith(("http://", "https://"))]
# sito della UI -> parola che deve comparire nel nome del dominio cercato nella pagina
AUTO_SITES = {"streamingcommunity": "streamingcommunity"}

AUDIO_CHOICES = ('', 'it', 'en', 'all')
AUDIO_LABELS = {'it': 'ITA', 'en': 'ENG', 'all': 'ITA+ENG'}

domain_lock = threading.Lock()
_LABEL_RE = re.compile(r'^[a-z0-9]{2,24}$')                      # solo l'estensione: pet, to, build
_HOST_RE = re.compile(r'^(?:[a-z0-9-]+\.)+[a-z0-9-]{2,}$')       # dominio completo: streamingcommunityz.build


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    """Scrittura atomica (file temporaneo + rinomina), cosi' un lettore non trova mai un file a meta'."""
    tmp = f"{path}.tmp{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        with open(path, "w", encoding="utf-8") as f:       # es. file montato da solo: non si puo' sostituire
            json.dump(data, f, indent=4, ensure_ascii=False)


def _pin_domains():
    """VibraVid, a ogni avvio e poi ogni 30 minuti, riscarica domains.json dal suo tracker online e
    cancella le modifiche fatte qui. Con DEFAULT.fetch_domain_online = false usa invece il file locale.
    Dalla 1.5.0 la config e' config.toml (si modifica solo quella riga, commenti e resto restano com'erano);
    se c'e' ancora solo il vecchio config.json si usa quello."""
    if os.path.exists(CONFIG_FILE):
        return _pin_domains_toml()
    return _pin_domains_json()


def _pin_domains_toml():
    try:
        import tomlkit
    except ImportError:
        print("[DOMINIO] manca tomlkit: impossibile disattivare l'aggiornamento online dei domini")
        return False
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            doc = tomlkit.parse(f.read())
        section = doc.get("DEFAULT")
        if section is None:
            section = tomlkit.table()
            doc["DEFAULT"] = section
        if section.get("fetch_domain_online") is False:
            return True
        section["fetch_domain_online"] = False
        text = tomlkit.dumps(doc)
        tmp = f"{CONFIG_FILE}.tmp{os.getpid()}"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, CONFIG_FILE)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            with open(CONFIG_FILE, "w", encoding="utf-8", newline="\n") as f:   # es. file montato da solo: non si puo' sostituire
                f.write(text)
        return True
    except Exception as e:
        print(f"[DOMINIO] impossibile disattivare l'aggiornamento online: {e}")
        return False


def _pin_domains_json():
    cfg = _read_json(LEGACY_CONFIG_FILE, None)
    if not isinstance(cfg, dict):
        return False
    section = cfg.get("DEFAULT")
    if not isinstance(section, dict):
        section = cfg["DEFAULT"] = {}
    if section.get("fetch_domain_online") is False:
        return True
    section["fetch_domain_online"] = False
    try:
        _write_json(LEGACY_CONFIG_FILE, cfg)
        return True
    except OSError as e:
        print(f"[DOMINIO] impossibile disattivare l'aggiornamento online: {e}")
        return False


def _manual_cooldown_left(key):
    """Secondi che mancano alla fine dei 10 minuti dall'ultimo cambio a mano (0 = si puo' cercare)."""
    state = _read_json(DOMAIN_STATE_FILE, {})
    at = (state.get(key) or {}).get("manual_at") if isinstance(state, dict) else None
    if not isinstance(at, (int, float)):
        return 0
    left = MANUAL_COOLDOWN - (time.time() - at)
    return left if 0 < left <= MANUAL_COOLDOWN else 0


def _mark_manual(key):
    state = _read_json(DOMAIN_STATE_FILE, {})
    if not isinstance(state, dict):
        state = {}
    state[key] = {"manual_at": time.time()}
    try:
        _write_json(DOMAIN_STATE_FILE, state)
    except OSError as e:
        print(f"[DOMINIO] impossibile salvare l'ora del cambio manuale: {e}")


def _find_site_link(html, word):
    """Primo indirizzo nella pagina il cui dominio contiene `word` (es. streamingcommunityz.build)."""
    host_re = re.compile(r'^(?:[a-z0-9-]+\.)*[a-z0-9-]*' + re.escape(word) + r'[a-z0-9-]*\.[a-z0-9-]{2,}$')
    candidates = re.findall(r'href\s*=\s*["\'](https?://[^"\']+)["\']', html, re.I)
    candidates += re.findall(r'https?://[a-z0-9.-]+', html, re.I)      # se i link non stanno in un href
    for url in candidates:
        host = (urlparse(url).hostname or "").lower().strip(".")
        if host_re.match(host):
            return "https://" + host + "/"
    return None


def perform_auto_update(site_key, force=False):
    """Ritorna un dict: success, message, changed (domains.json modificato) e, se la ricerca e' stata saltata,
    skipped=True. force=True e' il pulsante "Cerca in automatico": parte sempre. Senza force (ricerca di titoli
    andata a vuoto) non parte se il dominio e' stato cambiato a mano da meno di 10 minuti."""
    key = (site_key or "").lower()
    word = AUTO_SITES.get(key)
    if not word:
        return {"success": False, "message": f"Ricerca automatica non supportata per {site_key}."}
    with domain_lock:
        left = 0 if force else _manual_cooldown_left(key)
        if left > 0:
            mins = max(1, -(-int(left) // 60))
            return {"success": False, "skipped": True,
                    "message": "Hai cambiato il dominio a mano da meno di 10 minuti: "
                               f"ricerca automatica non eseguita (riprova tra {mins} min o premi \"Cerca in automatico\")."}

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        new_url, problems = None, []
        for page in LINK_PAGES:
            name = urlparse(page).hostname or page
            try:
                resp = requests.get(page, headers=headers, timeout=15)
            except requests.RequestException as e:
                problems.append(f"{name}: non raggiungibile ({e.__class__.__name__})")
                continue
            if resp.status_code != 200:
                problems.append(f"{name}: errore {resp.status_code}")
                continue
            new_url = _find_site_link(resp.text, word)
            if new_url:
                break
            problems.append(f"{name}: nessun link trovato")
        if not new_url:
            return {"success": False, "message": "Dominio non trovato. " + "; ".join(problems) + "."}

        try:
            domains = _read_json(DOMAINS_FILE, {})
            if not isinstance(domains, dict):
                domains = {}
            entry = domains.get(key)
            if not isinstance(entry, dict):
                entry = domains[key] = {}
            host = urlparse(new_url).hostname
            pinned = _pin_domains()
            if (entry.get("full_url") or "").rstrip("/").lower() == new_url.rstrip("/"):
                return {"success": True, "message": f"Il dominio in uso ({host}) è già l'ultimo disponibile!", "changed": False, "pinned": pinned}
            entry["full_url"] = new_url
            if "domain" in entry:
                entry["domain"] = host.rsplit(".", 1)[-1]
            _write_json(DOMAINS_FILE, domains)
            return {"success": True, "message": f"Trovato e aggiornato al dominio: {host}", "changed": True, "pinned": pinned}
        except OSError as e:
            return {"success": False, "message": f"Impossibile salvare domains.json: {e}"}


def perform_manual_update(site_key, value):
    """Cambio a mano. `value` puo' essere solo l'estensione (pet) o il dominio completo (streamingcommunityz.build)."""
    key = (site_key or "").lower()
    raw = (value or "").strip().lower()
    scheme = "https"
    if "://" in raw:
        parsed_in = urlparse(raw)
        scheme = parsed_in.scheme if parsed_in.scheme in ("http", "https") else "https"
        raw = parsed_in.hostname or ""
    host_in = raw.split("/")[0].split("?")[0].strip(".")

    with domain_lock:
        domains = _read_json(DOMAINS_FILE, None)
        if not isinstance(domains, dict):
            return {"success": False, "error": "File domains.json non trovato", "code": 404}
        entry = domains.get(key)
        if not isinstance(entry, dict):
            return {"success": False, "error": "Sito non trovato nel file JSON", "code": 404}

        if _HOST_RE.match(host_in):                        # dominio completo
            new_url = f"{scheme}://{host_in}/"
        elif _LABEL_RE.match(host_in):                     # solo estensione: si cambia l'ultima parte dell'indirizzo attuale
            current = urlparse(entry.get("full_url") or "")
            parts = (current.hostname or "").split(".")
            if len(parts) < 2:
                return {"success": False, "code": 400,
                        "error": "Indirizzo attuale non valido: scrivi il dominio completo (es. streamingcommunityz.build)."}
            parts[-1] = host_in
            netloc = ".".join(parts) + (f":{current.port}" if current.port else "")
            new_url = f"{current.scheme or 'https'}://{netloc}/"
        else:
            return {"success": False, "code": 400,
                    "error": "Scrivi un'estensione (es. pet) oppure il dominio completo (es. streamingcommunityz.build)."}

        entry["full_url"] = new_url
        if "domain" in entry:
            entry["domain"] = (urlparse(new_url).hostname or "").rsplit(".", 1)[-1]
        try:
            _write_json(DOMAINS_FILE, domains)
        except OSError as e:
            return {"success": False, "error": f"Impossibile salvare domains.json: {e}", "code": 500}
        _mark_manual(key)
        pinned = _pin_domains()
        return {"success": True, "pinned": pinned,
                "message": f"Dominio salvato: {urlparse(new_url).hostname}"}


# -------------------------------------------------------
# Parsing progress yt-dlp
# -------------------------------------------------------
_ANSI_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

def strip_ansi(line):
    return _ANSI_RE.sub('', line).strip()

def parse_progress(line):
    """
    Prova a estrarre info di progresso da una riga di output.
    Supporta il formato VIBRAVID_PROGRESS emesso dal monkey-patch in manual.py,
    il formato standard yt-dlp e il formato Rich di VibraVid come fallback.
    Ritorna un dict con i campi da aggiornare, oppure None.
    """
    clean = strip_ansi(line)

    # Formato principale: VIBRAVID_PROGRESS|{"pct":45.2,"speed":"5MB/s","size":"...","segments":"24/355"}
    # Emesso dal monkey-patch in manual.py ad ogni aggiornamento di progresso.
    if 'VIBRAVID_PROGRESS|' in clean:
        try:
            payload = clean[clean.index('VIBRAVID_PROGRESS|') + len('VIBRAVID_PROGRESS|'):]
            data = json.loads(payload)
            pct = float(data.get('pct', 0))
            return {
                'phase': 'SCARICAMENTO',
                'percent': round(pct, 1),
                'speed': data.get('speed') or '',
                'file_size': data.get('size') or '',
                'segments': data.get('segments') or '',
                'eta': '',
            }
        except Exception:
            pass

    # Formato standard yt-dlp: [download]  45.3% of 1.23GiB at 2.34MiB/s ETA 00:32
    m = re.search(
        r'\[download\]\s+(\d+\.?\d*)%(?:\s+of\s+~?([\S]+))?(?:\s+at\s+([\S]+))?(?:\s+ETA\s+(\S+))?',
        clean
    )
    if m:
        return {
            'phase': 'SCARICAMENTO',
            'percent': float(m.group(1)),
            'file_size': m.group(2) or '',
            'speed': m.group(3) or '',
            'eta': m.group(4) or '',
            'segments': '',
        }

    if re.search(r'\[Merger\]|\[ffmpeg\]|Merging formats', clean):
        return {'phase': 'CONVERSIONE', 'percent': 99.0}

    return None

# -------------------------------------------------------
# Thread che segue lo stdout del processo + status file
# -------------------------------------------------------
def watch_job(job_id, proc, status_file):
    """
    Legge lo stdout del sottoprocesso riga per riga
    e aggiorna jobs[job_id] in tempo reale.
    Parallelamente, un sotto-thread legge il file di stato
    scritto dallo script bash (formato FASE|messaggio).
    """
    PHASE_ORDER = ['ATTESA', 'RICERCA', 'SCARICAMENTO', 'CONVERSIONE',
                   'COPIA IN CORSO', 'COMPLETATO', 'ERRORE']

    pct_file = status_file + '.pct'

    def file_watcher():
        while True:
            with jobs_lock:
                if not jobs.get(job_id, {}).get('active', False):
                    return
            # --- Legge il file di stato (fase/messaggio) ---
            try:
                if os.path.exists(status_file):
                    txt = open(status_file, 'r').read().strip()
                    if '|' in txt:
                        phase, _, msg = txt.partition('|')
                        phase = phase.strip().upper()
                        if phase in PHASE_ORDER:
                            with jobs_lock:
                                j = jobs[job_id]
                                cur = PHASE_ORDER.index(j['phase']) if j['phase'] in PHASE_ORDER else 0
                                new = PHASE_ORDER.index(phase)
                                if new >= cur or phase == 'ERRORE':
                                    j['phase'] = phase
                                if msg:
                                    j['message'] = msg.strip()
            except Exception:
                pass
            # --- Legge il file di progresso scritto da manual.py ---
            # Formato: "pct|speed|size|segments|episode"  es. "6.8|5.2MB/s|34MB/500MB|24/355|Grimm S01E01"
            try:
                if os.path.exists(pct_file):
                    pct_txt = open(pct_file, 'r').read().strip()
                    if pct_txt:
                        parts = pct_txt.split('|', 4)
                        pct = float(parts[0])
                        with jobs_lock:
                            j = jobs[job_id]
                            if j.get('phase') not in ('COMPLETATO', 'ERRORE'):
                                j['percent'] = pct
                                j['phase'] = 'SCARICAMENTO'
                                if len(parts) > 1 and parts[1]:
                                    j['speed'] = parts[1]
                                if len(parts) > 2 and parts[2]:
                                    j['file_size'] = parts[2]
                                if len(parts) > 3 and parts[3]:
                                    j['segments'] = parts[3]
                                if len(parts) > 4 and parts[4]:
                                    j['episode'] = parts[4]
            except Exception:
                pass
            time.sleep(0.5)

    fw = threading.Thread(target=file_watcher, daemon=True)
    fw.start()

    def process_line(line):
        """Processa una singola riga di output (già privata di \r/\n)."""
        line = line.strip()
        if not line:
            return
        upd = parse_progress(line)
        if upd:
            with jobs_lock:
                jobs[job_id].update(upd)
            return
        # Formato FASE|messaggio scritto su stdout
        if '|' in line:
            parts = line.split('|', 1)
            if parts[0].strip().upper() in PHASE_ORDER:
                with jobs_lock:
                    jobs[job_id]['phase'] = parts[0].strip().upper()
                    jobs[job_id]['message'] = parts[1].strip()
                return
        with jobs_lock:
            jobs[job_id]['log'] = strip_ansi(line)[-200:]

    try:
        # Legge a chunk e divide su \r e \n così cattura le progress bar
        # che VibraVid sovrascrive con \r (carriage return) senza \n
        buf = ""
        while True:
            chunk = proc.stdout.read(512)
            if not chunk:
                if buf.strip():
                    process_line(buf)
                break
            buf += chunk
            parts = re.split(r'[\r\n]', buf)
            for part in parts[:-1]:   # tutte le righe complete
                process_line(part)
            buf = parts[-1]           # eventuale frammento incompleto
    except Exception:
        pass
    finally:
        proc.wait()
        with jobs_lock:
            j = jobs[job_id]
            j['active'] = False
            j['end_time'] = time.time()
            if j['phase'] not in ('COMPLETATO', 'ERRORE'):
                j['phase'] = 'COMPLETATO' if proc.returncode == 0 else 'ERRORE'
            if proc.returncode == 0:
                j['percent'] = 100.0

def cleanup_jobs():
    """Rimuove i job completati/errori dopo 5 minuti."""
    while True:
        time.sleep(60)
        cutoff = time.time() - 300
        with jobs_lock:
            to_del = [jid for jid, j in jobs.items()
                      if not j['active'] and (j.get('end_time') or 0) < cutoff]
            for jid in to_del:
                del jobs[jid]
                job_procs.pop(jid, None)
                sf = os.path.join(STATUS_DIR, f"{jid}.txt")
                for path in (sf, sf + '.pct'):
                    try:
                        os.remove(path)
                    except OSError:
                        pass

# -------------------------------------------------------
# Routes Flask
# -------------------------------------------------------

@app.route('/api/version')
def api_version():
    return jsonify({"vibravid": _vibravid_version()})

@app.route('/')
def index():
    return render_template('index.html')

# -------------------------------------------------------
# Copertine
# search_json.py restituisce per ogni titolo il campo "image" (URL sul CDN del sito).
# Il browser non lo scarica direttamente (domini che ruotano, hotlink/referer, DNS
# bloccati): passa da /api/cover, che scarica l'immagine lato server una volta sola
# e la tiene in cache su disco.
# -------------------------------------------------------
COVER_DIR = "/tmp/vibravid_covers"
COVER_MAX_BYTES = 5 * 1024 * 1024
COVER_MAX_FILES = 600
COVER_HOSTS = set()      # host visti nei risultati di ricerca: sono gli unici scaricabili
_cover_failed = {}       # chiave cache -> istante fino a cui non ritentare
os.makedirs(COVER_DIR, exist_ok=True)

def _remember_cover_hosts(results):
    """Registra gli host delle copertine appena ricevute da search_json.py."""
    if not isinstance(results, list):
        return
    for item in results:
        if isinstance(item, dict) and item.get('image'):
            host = urlparse(str(item['image'])).hostname
            if host:
                COVER_HOSTS.add(host.lower())

def _is_public_host(host):
    """False se l'host risolve verso la rete locale (protezione SSRF)."""
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split('%')[0])
            if (ip.is_private or ip.is_loopback or ip.is_link_local or
                    ip.is_reserved or ip.is_multicast or ip.is_unspecified):
                return False
        return bool(infos)
    except (OSError, ValueError):
        return False

def _fetch_cover(url):
    """Scarica l'immagine. Ritorna (bytes, content_type) oppure (None, None)."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
    }
    for _ in range(5):   # redirect e un eventuale secondo tentativo col Referer
        p = urlparse(url)
        if p.scheme not in ('http', 'https') or not p.hostname or not _is_public_host(p.hostname):
            return None, None
        r = requests.get(url, headers=headers, timeout=10, stream=True, allow_redirects=False)
        try:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get('Location'):
                url = urljoin(url, r.headers['Location'])
                continue
            if r.status_code == 403 and 'Referer' not in headers:
                bare_host = re.sub(r'^cdn\.', '', p.hostname)
                headers['Referer'] = p.scheme + '://' + bare_host + '/'
                continue
            if r.status_code != 200:
                return None, None
            ctype = r.headers.get('Content-Type', '').split(';')[0].strip().lower()
            # Solo immagini raster: un SVG servito dal nostro dominio potrebbe contenere script
            if not ctype.startswith('image/') or 'svg' in ctype:
                return None, None
            data = b''
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > COVER_MAX_BYTES:
                    return None, None
            return (data, ctype) if data else (None, None)
        finally:
            r.close()
    return None, None

def _prune_covers():
    """Tiene la cache sotto COVER_MAX_FILES eliminando i file piu' vecchi."""
    try:
        files = sorted((os.path.join(COVER_DIR, f) for f in os.listdir(COVER_DIR)), key=os.path.getmtime)
        for path in files[:max(0, len(files) - COVER_MAX_FILES)]:
            os.remove(path)
    except OSError:
        pass

@app.route('/api/cover')
def cover_api():
    url = request.args.get('u', '')
    host = (urlparse(url).hostname or '').lower()
    if host not in COVER_HOSTS:
        return ('', 404)

    key = hashlib.sha1(url.encode('utf-8')).hexdigest()
    img_path = os.path.join(COVER_DIR, key + '.img')
    type_path = os.path.join(COVER_DIR, key + '.type')
    data = ctype = None
    try:
        with open(img_path, 'rb') as f:
            data = f.read()
        with open(type_path, 'r') as f:
            ctype = f.read().strip()
    except OSError:
        data = ctype = None

    if data is None:
        if _cover_failed.get(key, 0) > time.time():
            return ('', 404)
        try:
            data, ctype = _fetch_cover(url)
        except Exception:
            data = ctype = None
        if data is None:
            _cover_failed[key] = time.time() + 600   # niente martellamento per 10 minuti
            return ('', 404)
        try:
            for path, content, mode in ((img_path, data, 'wb'), (type_path, ctype, 'w')):
                with open(path + '.tmp', mode) as f:
                    f.write(content)
                os.replace(path + '.tmp', path)
            _prune_covers()
        except OSError:
            pass

    resp = Response(data, mimetype=ctype)
    resp.headers['Cache-Control'] = 'public, max-age=604800, immutable'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return resp

@app.route('/api/search', methods=['POST'])
def search_api():
    try:
        env = os.environ.copy()
        env['VIBRA_SITE'] = request.form.get('site', 'streamingcommunity')
        result = subprocess.run(
            ["python3", "/app/search_json.py", request.form['query']],
            env=env, capture_output=True, text=True
        )
        # The script's real output is always the last printed line (a JSON blob).
        # Any earlier stray lines (import-time warnings, fallback logs, etc.) are
        # ignored instead of breaking json.loads() on the whole stdout.
        lines = [l for l in result.stdout.strip().splitlines() if l.strip()]
        data = json.loads(lines[-1]) if lines else [{"error": "Nessun output dallo script"}]
        _remember_cover_hosts(data)
        return jsonify(data)
    except Exception as e:
        return jsonify([{"error": str(e)}])

@app.route('/api/tv_info', methods=['POST'])
def tv_info_api():
    try:
        env = os.environ.copy()
        env['VIBRA_SITE'] = request.form.get('site', 'streamingcommunity')
        result = subprocess.run(
            ["python3", "/app/get_episodes.py", request.form['media_id'], request.form['slug']],
            env=env, capture_output=True, text=True
        )
        # See /api/search: only the last stdout line is the actual JSON payload.
        lines = [l for l in result.stdout.strip().splitlines() if l.strip()]
        return jsonify(json.loads(lines[-1]) if lines else [{"error": "Nessun output dallo script"}])
    except Exception as e:
        return jsonify([{"error": str(e)}])

@app.route('/api/start', methods=['POST'])
def start_task():
    job_id = str(uuid.uuid4())[:8]
    title = request.form.get('ricerca', 'Download')
    site = request.form.get('site', 'streamingcommunity')
    stagione = request.form.get('stagione', '*')
    episodio = request.form.get('episodio', '*')
    # Lingua dell'audio da scaricare: '' = come da config di VibraVid, oppure it / en / all.
    # Vale solo per StreamingCommunity (le altre sorgenti non hanno le lingue nel catalogo).
    audio = request.form.get('audio', '')
    if audio not in AUDIO_CHOICES or site != 'streamingcommunity':
        audio = ''

    # File di stato per questo specifico job
    # downloader.sh deve leggere la variabile d'ambiente STATUS_FILE
    status_file = os.path.join(STATUS_DIR, f"{job_id}.txt")
    with open(status_file, 'w') as f:
        f.write("RICERCA|Avvio ricerca...")

    env = os.environ.copy()
    env.update({
        "RICERCA": title,
        "STAGIONE": stagione,
        "EPISODI": episodio,
        "SITE": site,
        "VV_AUDIO": audio,            # letto da manual.py (filtro audio) e da downloader.sh (sottotitoli)
        "STATUS_FILE": status_file,   # <-- il tuo downloader.sh deve usare questa var
    })

    proc = subprocess.Popen(
        ["/bin/bash", "/config/downloader.sh"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    # Costruisce etichetta leggibile
    label = title
    if stagione != '*':
        label += f" S{int(stagione):02d}"
        if episodio and episodio != '*':
            eps = episodio.split(',')
            label += (f"E{int(eps[0]):02d}" if len(eps) == 1 else f" ({len(eps)} ep)")
    if audio:
        label += f" · {AUDIO_LABELS[audio]}"

    with jobs_lock:
        jobs[job_id] = {
            'id': job_id,
            'title': label,
            'site': site,
            'phase': 'RICERCA',
            'percent': 0.0,
            'speed': '',
            'eta': '',
            'file_size': '',
            'segments': '',
            'episode': '',
            'message': 'Avvio...',
            'log': '',
            'active': True,
            'start_time': time.time(),
            'end_time': None,
        }

    with jobs_lock:
        job_procs[job_id] = proc

    t = threading.Thread(target=watch_job, args=(job_id, proc, status_file), daemon=True)
    t.start()

    return jsonify({"status": "started", "job_id": job_id})

@app.route('/api/jobs')
def get_jobs():
    with jobs_lock:
        return jsonify({jid: dict(j) for jid, j in jobs.items()})

@app.route('/api/cancel/<job_id>', methods=['POST'])
def cancel_job(job_id):
    with jobs_lock:
        j = jobs.get(job_id)
        if not j or not j.get('active'):
            return jsonify({"success": False, "error": "Job non trovato o già terminato"}), 404
        proc = job_procs.get(job_id)
    if proc:
        try:
            proc.kill()
        except Exception:
            pass
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id]['phase'] = 'ERRORE'
            jobs[job_id]['active'] = False
            jobs[job_id]['end_time'] = time.time()
            jobs[job_id]['message'] = 'Annullato dall\'utente'
    return jsonify({"success": True})

@app.route('/api/events')
def sse_events():
    """
    Server-Sent Events: invia lo stato di tutti i job ogni 300ms.
    Il client si aggiorna in tempo reale senza polling.
    """
    def generate():
        last_data = ""
        while True:
            with jobs_lock:
                data = json.dumps({jid: dict(j) for jid, j in jobs.items()})
            if data != last_data:
                yield f"data: {data}\n\n"
                last_data = data
            time.sleep(0.3)

    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',   # disabilita buffering nginx
        }
    )

# Compat con vecchio codice (non più usato dal frontend nuovo)
@app.route('/api/status')
def get_status():
    with jobs_lock:
        active = [j for j in jobs.values() if j['active']]
        if active:
            j = active[-1]
            return jsonify({"phase": j['phase'], "message": j.get('message', '')})
    return jsonify({"phase": "ATTESA", "message": "In attesa..."})

@app.route('/api/auto_update_domain', methods=['POST'])
def auto_update_domain_api():
    data = request.get_json(silent=True) or {}
    return jsonify(perform_auto_update(data.get('site'), force=bool(data.get('force'))))

@app.route('/api/update_domain', methods=['POST'])
def update_domain():
    data = request.get_json(silent=True) or {}
    sito = data.get('site')
    nuovo = data.get('new_domain')
    if not sito or not nuovo:
        return jsonify({"success": False, "error": "Dati mancanti"}), 400
    res = perform_manual_update(sito, nuovo)
    return jsonify(res), (200 if res.get("success") else res.get("code", 400))

if __name__ == '__main__':
    threading.Thread(target=cleanup_jobs, daemon=True).start()
    app.run(host='0.0.0.0', port=1337, threaded=True)
