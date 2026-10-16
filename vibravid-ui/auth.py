"""
Autenticazione di VibraVid UI.

Piu' utenti, ognuno con la sua password (salvata solo come hash in auth.json oppure nelle variabili
d'ambiente). Sessione = cookie firmato, HttpOnly + SameSite=Lax (+ Secure quando la connessione e'
HTTPS). Tutte le route sono protette di default: serve il login per qualsiasi pagina, /api/*, il
flusso /api/events e le copertine. Restano pubblici solo la pagina di login, il suo stile e /healthz.
I download sono condivisi: ogni utente vede e puo' annullare quelli di tutti.

Agganciato ad app.py con una riga:   init_auth(app)

Gestione utenti (dentro il container):
    python3 /config/auth.py set-password [--user nome]   primo utente, oppure cambia la password
    python3 /config/auth.py add-user nome                aggiunge un utente
    python3 /config/auth.py remove-user nome             elimina un utente (mai l'ultimo)
    python3 /config/auth.py list-users                   elenca gli utenti
    (aggiungi --password-stdin per leggere la password dallo standard input)

Variabili d'ambiente opzionali:
    VV_USER, VV_PASSWORD_HASH   un solo utente da compose, al posto di auth.json (attenzione ai $ -> $$)
    VV_SECRET_KEY               chiave di firma dei cookie (default: .secret_key generata da sola)
    VV_DATA_DIR                 dove tenere auth.json e .secret_key (default: cartella di app.py)
    VV_PROXY_HOPS               quanti proxy fidati davanti all'app (default 1 = nginx; 0 = nessuno)
    VV_ALLOWED_HOSTS            host extra accettati nell'header Origin, separati da virgola
    VV_COOKIE_SECURE            "0" per non marcare Secure il cookie (default: Secure se HTTPS)
    VV_PORTAL_URL               indirizzo del portale Casa (es. https://mimolab.duckdns.org)
    VV_CASA_VERIFY_URL          login unico con Casa: indirizzo interno con cui chiedere a Casa chi sei,
                                es. http://192.168.1.34:8100/auth/verify?service=vibravid
    VV_CASA_COOKIE              nome del cookie di Casa (default: casa_session)
"""
import getpass
import hashlib
import hmac
import json
import os
import posixpath
import re
import secrets
import sys
import threading
import time
from datetime import timedelta
import urllib.error
import urllib.request
from urllib.parse import quote, urlparse

from flask import (Response, g, jsonify, redirect, render_template, request,
                   session, url_for)
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

DATA_DIR = os.environ.get('VV_DATA_DIR') or os.path.dirname(os.path.abspath(__file__))
AUTH_FILE = os.path.join(DATA_DIR, 'auth.json')
SECRET_FILE = os.path.join(DATA_DIR, '.secret_key')

REMEMBER_DAYS = 30          # "Resta connesso": sessione che scorre, rinnovata a ogni visita
SESSION_HOURS = 12          # senza "Resta connesso": scade dopo 12 ore di inattivita'
ABSOLUTE_MAX_DAYS = 90      # tetto assoluto: dopo 90 giorni il login va rifatto comunque
MAX_FAILS = 5               # tentativi sbagliati per IP ...
FAIL_WINDOW = 15 * 60       # ... entro questa finestra ...
LOCK_SECONDS = 15 * 60      # ... poi quell'IP e' bloccato per tanto
GLOBAL_FAIL_LIMIT = 30      # troppi errori da IP diversi: ogni tentativo viene rallentato
MIN_PASSWORD_LEN = 8
USERNAME_RE = re.compile(r'^[a-z0-9._-]{2,32}$')

# Pubblico senza login. Il resto, compresi /api/* e /static/js/app.js, richiede la sessione.
PUBLIC_ENDPOINTS = {'login_page', 'login_submit', 'healthz'}
PUBLIC_STATIC = ('css/', 'img/', 'js/theme.js', 'js/icons.js', 'js/login.js')

_lock = threading.Lock()
_fails = {}                 # ip -> [istanti dei tentativi sbagliati]
_users_cache = {'mtime': None, 'value': {}}
# Hash finto: se l'utente non esiste si controlla comunque una password, cosi' i tempi non lo rivelano
_DUMMY_HASH = generate_password_hash('utente-inesistente')


# ───────────────────────────── utenti ─────────────────────────────
def _norm(name):
    """Nomi utente senza distinzione tra maiuscole e minuscole (la tastiera del telefono aiuta poco)."""
    return str(name or '').strip().lower()


def _users():
    """{nome: hash}. Vuoto se il login non e' ancora configurato."""
    env_hash = os.environ.get('VV_PASSWORD_HASH')
    if env_hash:
        return {_norm(os.environ.get('VV_USER') or 'admin'): env_hash}
    try:
        mtime = os.path.getmtime(AUTH_FILE)
    except OSError:
        return {}
    if _users_cache['mtime'] != mtime:           # riletto solo se il file cambia
        value = {}
        try:
            with open(AUTH_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d.get('users'), dict):
                value = {_norm(k): str(v) for k, v in d['users'].items() if v}
            elif d.get('password_hash'):          # vecchio formato a utente singolo
                value = {_norm(d.get('user') or 'admin'): str(d['password_hash'])}
        except (OSError, ValueError, AttributeError):
            value = {}
        _users_cache.update(mtime=mtime, value=value)
    return dict(_users_cache['value'])


def _fingerprint(user, pw_hash):
    """Legato alla password: cambiandola, tutte le sessioni gia' aperte decadono."""
    return hashlib.sha256((user + ':' + pw_hash).encode('utf-8')).hexdigest()[:24]


def _secret_key():
    env = os.environ.get('VV_SECRET_KEY')
    if env:
        return env
    try:
        with open(SECRET_FILE, 'r') as f:
            key = f.read().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(key)
    except OSError:
        print('[auth] ATTENZIONE: non riesco a salvare .secret_key, '
              'dopo ogni riavvio bisognera\' rifare il login.', file=sys.stderr)
    return key


# ───────────────────────────── login unico con Casa ─────────────────────────────
# Casa mette il suo cookie su tutto il dominio (es. mimolab.duckdns.org), quindi il browser lo manda
# anche qui. VibraVid non lo interpreta: lo gira a Casa (rete interna) e Casa risponde chi e' e se
# ha il permesso. Se Casa non risponde o il cookie manca, resta il login normale di VibraVid.
CASA_VERIFY_URL = os.environ.get('VV_CASA_VERIFY_URL', '').strip()
CASA_COOKIE = os.environ.get('VV_CASA_COOKIE', 'casa_session').strip() or 'casa_session'
CASA_CACHE_OK = 20          # secondi: quanto ci si fida di una risposta positiva (il logout da Casa vale entro questo tempo)
CASA_CACHE_NO = 5
CASA_USER_RE = re.compile(r'^[A-Za-z0-9._-]{2,32}$')
CASA_TRY_COOKIE = 'vv_casa_try'
_casa_cache = {}
_casa_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _portal_url():
    u = (os.environ.get('VV_PORTAL_URL') or '').strip().rstrip('/')
    return u if u.startswith(('http://', 'https://')) else ''


def _casa_enabled():
    return bool(CASA_VERIFY_URL and _portal_url())


def _on_portal_domain():
    """True se questa richiesta arriva da un indirizzo sotto il dominio di Casa (dove il cookie condiviso esiste).
    Dall'IP della rete locale (192.168.x.x:1337) no: li' vale solo il login di VibraVid."""
    base = urlparse(_portal_url()).hostname
    mine = urlparse('//' + request.host).hostname
    return bool(base and mine) and (mine == base or mine.endswith('.' + base))


def _casa_check():
    """('ok', nome) | ('deny', None) | ('none', None) | ('error', None)"""
    if not _casa_enabled():
        return ('none', None)
    token = request.cookies.get(CASA_COOKIE, '')
    if not token or len(token) > 4096:
        return ('none', None)
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    with _lock:
        hit = _casa_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    try:
        req = urllib.request.Request(CASA_VERIFY_URL, headers={'Cookie': '%s=%s' % (CASA_COOKIE, token)})
        with _casa_opener.open(req, timeout=2) as r:
            who = (r.headers.get('X-Auth-User') or '').strip()
            result = ('ok', who) if r.status == 204 and CASA_USER_RE.match(who) else ('none', None)
    except urllib.error.HTTPError as e:
        result = ('deny', None) if e.code == 403 else ('none', None)
    except Exception:
        result = ('error', None)
    ttl = CASA_CACHE_OK if result[0] == 'ok' else CASA_CACHE_NO
    with _lock:
        if len(_casa_cache) > 500:
            for k in [k for k, v in _casa_cache.items() if v[0] < now]:
                _casa_cache.pop(k, None)
        _casa_cache[key] = (now + ttl, result)
    return result


def _casa_login_redirect():
    """Redirect verso il login di Casa (che poi rimanda qui), oppure None se non e' il caso:
    non sul dominio di Casa, Casa non risponde, o il giro e' gia' stato fatto (niente cicli)."""
    if not _casa_enabled() or not _on_portal_domain():
        return None
    if request.cookies.get(CASA_TRY_COOKIE) or request.args.get('local') == '1':
        return None
    if _casa_check()[0] == 'error':
        return None
    nxt = _safe_next(request.args.get('next', '/')) if request.endpoint == 'login_page' else _safe_next(request.full_path.rstrip('?') if request.method == 'GET' else '/')
    back = request.host_url.rstrip('/') + nxt
    resp = redirect(_portal_url() + '/?next=' + quote(back, safe=''))
    resp.set_cookie(CASA_TRY_COOKIE, '1', max_age=15, httponly=True, samesite='Lax',
                    secure=request.is_secure)
    return resp


def _casa_denied_page():
    html = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>VibraVid</title><body style="font-family:system-ui;max-width:30rem;margin:18vh auto;padding:0 1.2rem;'
            'background:#1d1916;color:#efe5d8"><h1 style="font-family:Georgia,serif">Accesso non consentito</h1>'
            '<p>Il tuo account di Casa non ha accesso a VibraVid. Chiedi all\'amministratore di assegnartelo.</p>'
            '<p><a style="color:#de9a6b" href="%s">Torna a Casa</a></p></body>' % (_portal_url() or '/'))
    return Response(html, status=403, mimetype='text/html')


# ───────────────────────────── anti brute-force ─────────────────────────────
def _client_ip():
    return request.remote_addr or '?'


def _locked_for(ip):
    """Secondi residui di blocco per questo IP (0 = libero)."""
    now = time.time()
    with _lock:
        recent = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        if recent:
            _fails[ip] = recent
        else:
            _fails.pop(ip, None)
        if len(recent) >= MAX_FAILS:
            return max(0, int(recent[-1] + LOCK_SECONDS - now))
    return 0


def _register_fail(ip):
    now = time.time()
    with _lock:
        _fails.setdefault(ip, []).append(now)
        if len(_fails) > 5000:                    # la memoria resta limitata
            for k in [k for k, v in _fails.items() if now - v[-1] > FAIL_WINDOW]:
                _fails.pop(k, None)


def _global_fail_count():
    now = time.time()
    with _lock:
        return sum(1 for v in _fails.values() for t in v if now - t < FAIL_WINDOW)


# ───────────────────────────── sessione ─────────────────────────────
def _session_user():
    """Nome utente se la sessione e' valida, altrimenti None."""
    name = session.get('u')
    pw_hash = _users().get(name) if name else None
    if not pw_hash or session.get('fp') != _fingerprint(name, pw_hash):
        return None
    now = time.time()
    iat = session.get('iat', 0)
    if now - iat > ABSOLUTE_MAX_DAYS * 86400:
        return None
    seen = session.get('seen', iat)
    if not session.get('remember') and now - seen > SESSION_HOURS * 3600:
        return None
    if now - seen > 300:                          # non riscrive il cookie a ogni richiesta
        session['seen'] = now
    return name


def _safe_next(target):
    """Solo percorsi interni: niente https://sito-esterno o //sito-esterno (open redirect)."""
    if not target or not target.startswith('/') or target.startswith('//') or '\\' in target:
        return '/'
    if urlparse(target).netloc:
        return '/'
    return target


def _same_origin():
    """Difesa CSRF in piu' rispetto a SameSite: le richieste che modificano qualcosa devono
    arrivare dal nostro stesso sito."""
    if request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return False
    origin = request.headers.get('Origin')
    if not origin:
        return True                               # curl, script: protetti comunque dal cookie SameSite
    if origin == 'null':
        return False
    host = urlparse(origin).hostname
    mine = urlparse('//' + request.host).hostname
    extra = {h.strip().lower() for h in os.environ.get('VV_ALLOWED_HOSTS', '').split(',') if h.strip()}
    return bool(host) and (host == mine or host.lower() in extra)


# ───────────────────────────── route ─────────────────────────────
def _render_login(status=200, error='', info=''):
    resp = Response(render_template(
        'login.html',
        error=error,
        info=info,
        configured=bool(_users()),
        next=_safe_next(request.values.get('next', '/')),
        username=request.form.get('username', ''),
    ), status=status)
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def login_page():
    who = _casa_check()[0]
    if who == 'ok' or _session_user():
        return redirect(_safe_next(request.args.get('next', '/')))
    if who == 'deny':
        return _casa_denied_page()
    to_casa = _casa_login_redirect()
    if to_casa:
        return to_casa
    info = ''
    if request.cookies.get(CASA_TRY_COOKIE) and _casa_enabled() and _on_portal_domain():
        info = 'Il login di Casa non e\' arrivato fin qui: accedi con le credenziali di VibraVid.'
    return _render_login(info=info)


def login_submit():
    users = _users()
    if not users:
        return _render_login(503)
    ip = _client_ip()
    wait = _locked_for(ip)
    if wait:
        minutes = max(1, (wait + 59) // 60)
        resp = _render_login(429, error='Troppi tentativi. Riprova tra %d %s.' % (minutes, 'minuto' if minutes == 1 else 'minuti'))
        resp.headers['Retry-After'] = str(wait)
        return resp
    if _global_fail_count() > GLOBAL_FAIL_LIMIT:
        time.sleep(2)

    name = _norm(request.form.get('username', ''))
    password = request.form.get('password', '')
    stored = users.get(name)
    # La password viene verificata sempre (con un hash finto se l'utente non esiste):
    # i tempi non rivelano se e' sbagliato l'utente o la password
    try:
        pw_ok = check_password_hash(stored or _DUMMY_HASH, password)
    except Exception:
        pw_ok = False
    if not (stored and pw_ok):
        _register_fail(ip)
        return _render_login(401, error='Credenziali non valide.')

    with _lock:
        _fails.pop(ip, None)
    remember = request.form.get('remember') == '1'
    now = time.time()
    session.clear()
    session.update(u=name, fp=_fingerprint(name, stored), iat=now, seen=now, remember=remember)
    session.permanent = remember                  # True: cookie con scadenza (30 giorni, a scorrimento)
    return redirect(_safe_next(request.form.get('next', '/')))


def logout():
    session.clear()
    if g.get('auth_via') == 'casa' and _portal_url():
        return redirect(_portal_url())             # il logout vero si fa su Casa
    if _casa_enabled() and _on_portal_domain():
        return redirect(url_for('login_page', local='1'))   # senza questo il login di Casa ti riporterebbe subito dentro
    return redirect(url_for('login_page'))


def api_me():
    return jsonify({'user': g.get('auth_user')})


def healthz():
    return Response('ok', mimetype='text/plain')


# ───────────────────────────── guardia globale ─────────────────────────────
def _is_public_static():
    if request.endpoint != 'static':
        return False
    name = (request.view_args or {}).get('filename', '')
    if '..' in name.split('/'):
        return False
    return posixpath.normpath(name).startswith(PUBLIC_STATIC)


def _guard():
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and not _same_origin():
        return Response('Richiesta da un altro sito rifiutata.', status=403, mimetype='text/plain')

    if request.endpoint in PUBLIC_ENDPOINTS or _is_public_static():
        return None

    kind, casa_user = _casa_check()
    if kind == 'ok':
        g.auth_user, g.auth_via = casa_user, 'casa'
        if request.cookies.get(CASA_TRY_COOKIE):
            g.clear_try = True                     # il giro con Casa e' riuscito
        return None

    user = _session_user()
    if user:
        g.auth_user = user
        return None

    if kind == 'deny':
        if request.path.startswith('/api/'):
            return jsonify({'error': 'denied', 'message': 'Il tuo account non ha accesso a VibraVid.'}), 403
        return _casa_denied_page()
    if request.path.startswith('/api/'):
        return jsonify({'error': 'auth', 'message': 'Sessione scaduta: rifai il login.'}), 401
    target = request.full_path.rstrip('?') if request.method == 'GET' else '/'
    return redirect(url_for('login_page', next=_safe_next(target)))


def _security_headers(resp):
    if g.get('clear_try'):
        resp.delete_cookie(CASA_TRY_COOKIE)
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('X-Frame-Options', 'DENY')
    resp.headers.setdefault('Referrer-Policy', 'same-origin')
    resp.headers.setdefault('Content-Security-Policy', "frame-ancestors 'none'")
    return resp


class _Sessions(SecureCookieSessionInterface):
    """Cookie Secure solo se la richiesta e' HTTPS (nginx -> X-Forwarded-Proto), cosi'
    provando in locale su http non si resta bloccati in un ciclo di login."""
    def get_cookie_secure(self, app):
        if os.environ.get('VV_COOKIE_SECURE', '').lower() in ('0', 'false', 'no'):
            return False
        return request.is_secure


def init_auth(app):
    hops = int(os.environ.get('VV_PROXY_HOPS', '1'))
    if hops > 0:
        # Legge IP, schema e host reali dagli header X-Forwarded-* messi da nginx.
        # Per questo la porta 1337 non deve essere raggiungibile se non da nginx.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    app.secret_key = _secret_key()
    app.config.update(
        SESSION_COOKIE_NAME='vv_session',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        PERMANENT_SESSION_LIFETIME=timedelta(days=REMEMBER_DAYS),
        SESSION_REFRESH_EACH_REQUEST=True,
    )
    app.session_interface = _Sessions()

    app.before_request(_guard)
    app.after_request(_security_headers)
    app.add_url_rule('/login', 'login_page', login_page, methods=['GET'])
    app.add_url_rule('/login', 'login_submit', login_submit, methods=['POST'])
    app.add_url_rule('/logout', 'logout', logout, methods=['POST'])
    app.add_url_rule('/api/me', 'api_me', api_me, methods=['GET'])
    app.add_url_rule('/healthz', 'healthz', healthz, methods=['GET'])
    app.context_processor(lambda: {'auth_user': g.get('auth_user', '')})

    if not _users():
        print('[auth] Login NON configurato: nessuno puo\' entrare finche\' non imposti la password:\n'
              '       python3 %s set-password' % os.path.abspath(__file__), file=sys.stderr)


# ───────────────────────────── riga di comando ─────────────────────────────
def _save_users(users):
    tmp = AUTH_FILE + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump({'users': users}, f, indent=2)
    os.replace(tmp, AUTH_FILE)
    _users_cache['mtime'] = None


def _option(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else None


def _ask_password(argv, name):
    if '--password-stdin' in argv:                # per script / docker exec senza terminale
        pw = sys.stdin.readline().rstrip('\r\n')
        pw2 = pw
    else:
        pw = getpass.getpass('Password per "%s": ' % name)
        pw2 = getpass.getpass('Ripeti la password: ')
    if pw != pw2:
        print('Le due password non coincidono.', file=sys.stderr)
        return None
    if len(pw) < MIN_PASSWORD_LEN:
        print('Password troppo corta: almeno %d caratteri.' % MIN_PASSWORD_LEN, file=sys.stderr)
        return None
    return pw


def _fail(msg):
    print(msg, file=sys.stderr)
    return 1


def _cli(argv):
    if os.environ.get('VV_PASSWORD_HASH'):
        return _fail('Le credenziali arrivano da VV_PASSWORD_HASH (variabili d\'ambiente): '
                     'cambiale nel compose, qui auth.json non viene usato.')
    cmd = argv[0] if argv else ''
    users = _users()
    # Argomento positivo = nome utente (il primo che non e' un'opzione)
    positional = [a for a in argv[1:] if not a.startswith('--') and a != _option(argv, '--user')]
    name = _norm(_option(argv, '--user') or (positional[0] if positional else ''))

    if cmd == 'list-users':
        if not users:
            print('Nessun utente: usa set-password per crearne uno.')
        for u in sorted(users):
            print(u)
        return 0

    if cmd == 'set-password':
        if not name:
            if len(users) == 1:
                name = next(iter(users))
            elif not users:
                name = 'admin'
            else:
                return _fail('Piu\' utenti presenti (%s): indica quale, es. set-password nome.' % ', '.join(sorted(users)))
        if users and name not in users:
            return _fail('L\'utente "%s" non esiste. Per crearlo: add-user %s' % (name, name))
        if not USERNAME_RE.match(name):
            return _fail('Nome utente non valido: 2-32 caratteri tra lettere minuscole, numeri, . _ -')
        pw = _ask_password(argv, name)
        if pw is None:
            return 1
        users[name] = generate_password_hash(pw)
        _save_users(users)
        print('Fatto. Password di "%s" salvata. Le sue sessioni gia\' aperte sono state chiuse.' % name)
        return 0

    if cmd == 'add-user':
        if not name:
            return _fail('Uso: add-user nome')
        if not USERNAME_RE.match(name):
            return _fail('Nome utente non valido: 2-32 caratteri tra lettere minuscole, numeri, . _ -')
        if name in users:
            return _fail('L\'utente "%s" esiste gia\': per cambiargli la password usa set-password %s' % (name, name))
        pw = _ask_password(argv, name)
        if pw is None:
            return 1
        users[name] = generate_password_hash(pw)
        _save_users(users)
        print('Fatto. Utente "%s" aggiunto. Utenti: %s' % (name, ', '.join(sorted(users))))
        return 0

    if cmd == 'remove-user':
        if not name or name not in users:
            return _fail('Uso: remove-user nome  (utenti: %s)' % (', '.join(sorted(users)) or 'nessuno'))
        if len(users) == 1:
            return _fail('Non puoi eliminare l\'ultimo utente: nessuno potrebbe piu\' entrare.')
        del users[name]
        _save_users(users)
        print('Fatto. Utente "%s" eliminato e sessioni chiuse. Rimasti: %s' % (name, ', '.join(sorted(users))))
        return 0

    print(__doc__)
    return 1


if __name__ == '__main__':
    sys.exit(_cli(sys.argv[1:]))
