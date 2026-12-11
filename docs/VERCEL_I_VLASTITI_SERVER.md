# NeuroFocus: frontend na Vercelu, backend na sopstvenom serveru

Uputstvo za kratko javno postavljanje (npr. nekoliko dana dok profesori ocjenjuju projekat).

```
Profesor (pregledač) ──HTTPS──▶ https://<projekat>.vercel.app   (Next.js na Vercelu)
                                     │ /api/*  (Vercelov proksi)
                                     ▼
                              https://api.example.org             (vaš server: nginx → gunicorn → Django)
                                     │                     /admin/ se otvara direktno ovdje
                                     ▼
                                 PostgreSQL
```

Pregledač razgovara samo sa Vercel adresom. Vercel prosljeđuje `/api/*` vašem serveru, pa su sesijski kolačići „first-party“ i ne treba CORS.

Admin panel je dostupan na dva načina:
- direktno na adresi servera;
- **preko Vercela**, na `https://<projekat>.vercel.app/admin/`: Vercel prosljeđuje i `/admin/` i `/static/`. Ovo je korisno kada neka mreža blokira domen servera. Na primjer, Crnogorski Telekom je 11. 12. 2026. preusmjeravao `*.unitix.me` na `block.telekom.net`; preko Vercela korisnik nikad ne kontaktira taj domen direktno.

Admin i aplikacija na istoj Vercel adresi dijele isti sesijski kolačić: prijava u admin odjavljuje korisnika aplikacije u tom pregledaču. Za admin koristite poseban prozor (privatni) ili drugi pregledač.

Šta je u kodu već pripremljeno za ovaj raspored:
- **Bez keširanja:** svi `/api/` odgovori šalju `Cache-Control: no-store, private` (`config/middleware.py`). Vercel kešira odgovore spoljnog proksija ako ga zaglavlja ne spriječe, pa je ovo obavezno da korisnik nikad ne dobije tuđi odgovor iz keša.
- **CSRF preko proksija:** prijava prolazi kada je Vercel adresa u `DJANGO_CSRF_TRUSTED_ORIGINS`, a odbija se za svaku drugu (test `tests/test_proxy_deployment.py`).
- **Provjera pri buildu:** Vercel build se zaustavlja ako `NEUROFOCUS_API_ORIGIN` nije podešen (`next.config.ts`), umjesto da sajt tiho šalje zahtjeve na `127.0.0.1`.

---

## 1. Backend na serveru

Pretpostavka: Linux server sa javnim imenom (npr. `api.example.org`), Python 3.12+, PostgreSQL, nginx i certbot. Primjeri su za `/srv/neurofocus-backend` i korisnika `neurofocus`.

1. **Kod i zavisnosti**
   ```bash
   git clone <adresa-repozitorijuma-backenda> /srv/neurofocus-backend
   ```
   ```bash
   cd /srv/neurofocus-backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```
2. **Baza:** napravite PostgreSQL korisnika i bazu `neurofocus` sa jakom lozinkom.
3. **`.env`:** kopirajte `.env.production.example` u `.env` i popunite:

   | Varijabla | Vrijednost |
   |---|---|
   | `DJANGO_SECRET_KEY` | dug nasumičan niz, npr. `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
   | `DJANGO_DEBUG` | `false` |
   | `DJANGO_ALLOWED_HOSTS` | `api.example.org` |
   | `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://<projekat>.vercel.app,https://api.example.org` |
   | `NEUROFOCUS_FRONTEND_URL` | `https://<projekat>.vercel.app` (linkovi za reset lozinke) |
   | `DJANGO_SECURE_COOKIES` | `true` |
   | `DJANGO_SSL_REDIRECT` | `true` |
   | `DJANGO_CACHE` | `db` |
   | `THROTTLE_AUTH` | `60/min`: Vercel ne prosljeđuje stvarnu IP adresu, pa svi korisnici dijele jedan limit prijava |
   | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | podaci baze iz koraka 2 |
   | `DJANGO_EMAIL_*`, `DJANGO_DEFAULT_FROM_EMAIL` | SMTP, ako želite da reset lozinke šalje mail; bez toga sve ostalo radi |

   Vercel adresu dobijate u koraku 2 ovog uputstva. Dok je nemate, upišite privremenu, pa je promijenite i restartujte servis.
4. **Priprema baze i statičkih fajlova**
   ```bash
   .venv/bin/python manage.py migrate
   ```
   ```bash
   .venv/bin/python manage.py createcachetable
   ```
   ```bash
   .venv/bin/python manage.py collectstatic --noinput
   ```
   ```bash
   .venv/bin/python manage.py check --deploy
   ```
   Django odbija da se pokrene sa slabim tajnim ključem, `*` u hostovima ili nesigurnim kolačićima. To je namjerno.
5. **gunicorn kao servis:** kopirajte `deploy/neurofocus-backend.service` u `/etc/systemd/system/`, prilagodite putanje i korisnika, pa:
   ```bash
   sudo systemctl enable --now neurofocus-backend
   ```
6. **nginx i HTTPS:** iskoristite `deploy/nginx-api-only.conf.example`: samo `/api`, `/admin` i `/static`, a sve ostalo daje 404. Zamijenite `api.example.org`, pa izdajte besplatan sertifikat:
   ```bash
   sudo certbot --nginx -d api.example.org
   ```
7. **Provjera:** `/api/v1/exercises/` mora vratiti 200 i zaglavlje `cache-control` sa `no-store`.
   ```bash
   curl -s -D - -o /dev/null https://api.example.org/api/v1/exercises/
   ```

## 2. Frontend na Vercelu

1. Na Vercelu: **Add New → Project →** uvezite repozitorijum frontenda sa GitHuba. Framework se prepoznaje sam (Next.js).
2. **Environment Variables:**
   - `NEUROFOCUS_API_ORIGIN = https://api.example.org` (bez kose crte na kraju; ako je dodate, uklanja se automatski)
   - `NEUROFOCUS_ADMIN_ORIGIN = https://admin.example.org`: samo ako admin radi na drugom hostu nego API; bez nje se koristi API adresa
3. **Deploy.** Proksi se čita pri buildu: ako kasnije promijenite varijablu, pokrenite novi deploy (Deployments → Redeploy).
4. Upišite dobijenu **produkcionu** adresu (`https://<projekat>.vercel.app`) u `DJANGO_CSRF_TRUSTED_ORIGINS` i `NEUROFOCUS_FRONTEND_URL` na serveru, pa restartujte servis:
   ```bash
   sudo systemctl restart neurofocus-backend
   ```
5. Profesorima dajte **produkcionu** adresu, ne adresu pojedinačnog deploya (preview). Vercel preview adrese su po pravilu zaštićene prijavom na Vercel.

## 3. Nalozi i podaci za profesore

Nalog i lozinke za profesore su posebni, nikad vaši lični, i nikad u repozitorijumu.

1. **Admin nalog za profesore**, na serveru:
   ```bash
   .venv/bin/python manage.py createsuperuser
   ```
   Npr. `profesor-admin@<vaš domen>` sa novom jakom lozinkom. Superuser vidi i može da mijenja sve; ako želite da profesori samo gledaju, napravite običan staff nalog i dodijelite mu grupe „Istraživač“ i „Podrška“.
2. **Sintetički demo podaci** (50 naloga sa istorijom), da dashboard i analitika ne budu prazni. Skup je u repozitorijumu (`demo/demo_dataset.json.gz`), pa na serveru posle `git pull` treba samo (sa **novom** lozinkom, ne onom sa vašeg računara):
   ```bash
   DEMO_PASSWORD='<nova lozinka>' .venv/bin/python manage.py seed_demo --reset
   ```
   Za svjež skup sa današnjim datumima: u frontend repozitorijumu pokrenite `EXPORT_DEMO=../neurofocus-backend/demo/demo_dataset.json npx vitest run tests/export-demo-dataset.test.ts`, pa `gzip -9 -f` taj fajl, commitujte i povucite na server.
   - Korisnički nalog za profesore je npr. `demo-01@demo.neurofocus.test` (svih 50 demo naloga ima istu lozinku). Profesori mogu i da se registruju sami.
3. Adresu aplikacije, adresu admina i oba naloga pošaljite samo profesorima (u predaji ili mailom).

## 4. Završna provjera (u privatnom prozoru pregledača)

- [ ] `https://<projekat>.vercel.app` se otvara; prijava demo nalogom radi; kontrolna tabla prikazuje podatke.
- [ ] Odrađena kratka vježba se čuva i ima oznaku „Provjereno na serveru“.
- [ ] Registracija novog naloga radi.
- [ ] `https://<projekat>.vercel.app/admin/` (i direktno `https://api.example.org/admin/`) se otvara sa stilom (CSS), i prijava admin nalogom za profesore radi.
- [ ] U alatima za programere (Network) odgovori `/api/v1/…` imaju `cache-control: … no-store …`.
- [ ] Repozitorijumi na GitHubu ne sadrže `.env` ni `var/`.

## 5. Posle ocjenjivanja

- Obrišite demo naloge:
  ```bash
  .venv/bin/python manage.py seed_demo --remove
  ```
- Obrišite ili deaktivirajte admin nalog za profesore.
- Ugasite servis ili server, i po želji obrišite Vercel projekat.
