# Login di VibraVid UI

Un solo utente, password salvata solo come hash. Tutte le pagine e le API richiedono il login
(escluse `/login`, il suo stile e `/healthz`). Codice: `auth.py`; in `app.py` c'e' solo `init_auth(app)`.

## Prima configurazione / cambio password

Finche' non imposti una password nessuno puo' entrare (e la pagina di login lo dice).
Dal server, dentro il container (o dalla console di Portainer):

    docker exec -it <nome-container> python3 /config/auth.py set-password
    docker exec -it <nome-container> python3 /config/auth.py set-password --user altronome

- Minimo 10 caratteri. Il file `auth.json` (hash, permessi 600) e `.secret_key` stanno accanto ad `app.py`
  e sono ignorati da git.
- Cambiare la password chiude subito tutte le sessioni aperte, senza riavviare.
- "Resta connesso" = 30 giorni che scorrono a ogni visita (tetto assoluto 90). Senza spunta: 12 ore di inattivita'.
- 5 password sbagliate da uno stesso IP = blocco di 15 minuti.

## Dietro nginx

Togli la Access List / Basic Auth da questo host: il login e' dentro l'app. Servono gli header:

    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;

(Nginx Proxy Manager li imposta gia'.) L'app si fida di questi header, quindi la porta 1337 non deve
essere raggiungibile se non da nginx: niente `ports:` sul container, solo la rete Docker condivisa con nginx.

## Variabili d'ambiente (tutte opzionali)

| Variabile | Significato |
|---|---|
| `VV_USER`, `VV_PASSWORD_HASH` | credenziali da compose al posto di `auth.json` (nel compose i `$` vanno raddoppiati: `$$`) |
| `VV_SECRET_KEY` | chiave dei cookie (default: `.secret_key` generata da sola) |
| `VV_DATA_DIR` | dove tenere `auth.json` e `.secret_key` |
| `VV_PROXY_HOPS` | proxy fidati davanti all'app (default 1; `0` se non c'e' nessun proxy) |
| `VV_ALLOWED_HOSTS` | host extra accettati nell'header Origin, separati da virgola |
| `VV_COOKIE_SECURE` | `0` per non marcare Secure il cookie (default: Secure solo su HTTPS) |

Per annullare tutte le sessioni senza cambiare password: elimina `.secret_key` e riavvia.
