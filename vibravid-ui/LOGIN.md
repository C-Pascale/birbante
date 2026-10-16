# Login di VibraVid UI

Piu' utenti, ognuno con la sua password (salvata solo come hash). Tutte le pagine e le API richiedono il
login (escluse `/login`, il suo stile e `/healthz`). Codice: `auth.py`; in `app.py` c'e' solo `init_auth(app)`.
I download sono condivisi: ogni utente vede e puo' annullare quelli di tutti.

## Gestione utenti

Finche' non c'e' almeno un utente nessuno puo' entrare (e la pagina di login lo dice).
Dal server, dentro il container (o dalla console di Portainer):

    docker exec -it <nome-container> python3 /config/auth.py set-password --user carmine   # primo utente
    docker exec -it <nome-container> python3 /config/auth.py add-user maria                 # aggiunge un utente
    docker exec -it <nome-container> python3 /config/auth.py set-password maria             # cambia la sua password
    docker exec -it <nome-container> python3 /config/auth.py remove-user maria              # lo elimina
    docker exec -it <nome-container> python3 /config/auth.py list-users

- Nomi utente: 2-32 caratteri tra lettere, numeri, `.` `_` `-`. Maiuscole e minuscole sono equivalenti.
- Password: minimo 8 caratteri. Con un solo utente `set-password` non ha bisogno del nome.
- Non si puo' eliminare l'ultimo utente.
- Cambiare la password o rimuovere un utente chiude subito le sue sessioni (quelle degli altri restano),
  senza riavviare. Il vecchio `auth.json` a utente singolo viene letto e convertito alla prima modifica.
- `auth.json` (hash, permessi 600) e `.secret_key` stanno accanto ad `app.py` e sono ignorati da git.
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
| `VV_USER`, `VV_PASSWORD_HASH` | un solo utente da compose al posto di `auth.json` (i `$` vanno raddoppiati: `$$`); in questo caso i comandi sopra non si usano |
| `VV_SECRET_KEY` | chiave dei cookie (default: `.secret_key` generata da sola) |
| `VV_DATA_DIR` | dove tenere `auth.json` e `.secret_key` |
| `VV_PORTAL_URL` | indirizzo del portale "Casa" (es. `https://mimolab.duckdns.org`): in alto compare il tasto casetta per tornarci; con `VV_CASA_VERIFY_URL` serve anche per il login unico |
| `VV_CASA_VERIFY_URL` | login unico con Casa: indirizzo interno con cui VibraVid chiede a Casa chi sei, es. `http://192.168.1.34:8100/auth/verify?service=vibravid`. Funziona solo se VibraVid sta sotto il dominio di Casa (es. `birbante.mimolab.duckdns.org`) e Casa ha `PORTAL_COOKIE_DOMAIN`. Dall'IP della rete locale resta il login di VibraVid |
| `VV_CASA_COOKIE` | nome del cookie di Casa (default `casa_session`) |
| `VV_PROXY_HOPS` | proxy fidati davanti all'app (default 1; `0` se non c'e' nessun proxy) |
| `VV_ALLOWED_HOSTS` | host extra accettati nell'header Origin, separati da virgola |
| `VV_COOKIE_SECURE` | `0` per non marcare Secure il cookie (default: Secure solo su HTTPS) |

Per annullare tutte le sessioni senza cambiare password: elimina `.secret_key` e riavvia.
