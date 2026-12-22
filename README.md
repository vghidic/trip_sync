# tri_sync

Collaborative planner for trips

## Instalare

Instalați [uv](https://docs.astral.sh/uv/getting-started/installation/). Python nu trebuie instalat separat: uv descarcă automat o versiune compatibilă (≥ 3.13) dacă nu găsește una.

## Rulare

```sh
docker compose up -d db     # pornește PostgreSQL cu volum persistent
uv run manage.py migrate     # creează/actualizează schema PostgreSQL
uv run manage.py seed_demo_data  # creează datele mock comune, fără duplicate
uv run manage.py runserver   # pornește serverul pe http://127.0.0.1:8000
```

`uv run` creează și actualizează automat `.venv` cu dependențele din `pyproject.toml`, deci nu e nevoie să activați mediul virtual.
Setările PostgreSQL sunt citite din variabilele `POSTGRES_*`; copiați `.env.example` în `.env` pentru configurare locală.

### Date mock comune

Pentru ca toți dezvoltatorii să vadă aceeași stare inițială, rulați după migrații:

```sh
uv run manage.py seed_demo_data
```

Comanda este idempotentă: poate fi rulată de mai multe ori și folosește `get_or_create`
pentru utilizatori, tripul `lisbon`, participanți, destinații, propuneri, voturi,
itinerar, cheltuieli, invitație, constraint-ul de itinerar și linkul read-only.
Nu șterge datele existente și nu resetează baza de date.

Pentru o bază de date goală, fluxul complet este:

```sh
docker compose up -d db
uv run manage.py migrate
uv run manage.py seed_demo_data
uv run manage.py runserver
```

Conturile mock sunt create cu parole inutilizabile; ele servesc doar pentru
afișarea datelor și testarea relațiilor.

### Autentificare

Toate paginile cer un utilizator autentificat; fără sesiune sunteți redirecționați
la `/login/`. Creați un cont la `/register/` (nume, email, parolă de minim 8
caractere) și veți fi autentificați direct. Login-ul se face cu email și parolă;
„Sign out” din header vă deloghează. Pentru `/admin/` folosiți
`uv run manage.py createsuperuser`.

Rămân publice: `/login/`, `/register/`, linkurile de invitație `/join/...` și
linkurile read-only `/share/...`. Formularul de pe linkul de invitație creează
contul (sau autentifică) și adaugă utilizatorul în trip dacă invitația e activă.

### Propuneri și votare

Organizatorul poate introduce o destinație inițială la crearea excursiei, dar
aceasta rămâne o propunere și nu devine automat destinația finală. Membrii pot
propune destinații, activități, cazări și transferuri; activitățile pot aparține
oricărei destinații eligibile, iar data și ora lor trebuie să fie în perioada
excursiei.

Fluxul unei propuneri:

1. **Propusă** – un membru o adaugă; apare pe pagina deciziilor ca
   „Awaiting review”.
2. **Aprobată sau respinsă** – doar organizatorul decide, din
   `/trips/<slug>/decisions/proposals/`. Respingerea cere un motiv; propunerea
   respinsă rămâne vizibilă tuturor, cu motivul.
3. **Votată** – doar propunerile aprobate pot fi votate. Destinațiile se votează
   cu „da” sau „nu”, activitățile se notează de la 1 la 5, iar cazările și
   transferurile sunt legate de o destinație. Fiecare membru alege o singură
   cazare și un singur transfer per destinație (dacă alege altă opțiune în
   același oraș, votul se mută). Votul poate fi schimbat până la închiderea
   votării. Membrii văd rezultatele agregate; organizatorul vede toate
   buletinele individuale.

Autorul își poate **edita** propunerea cât timp nu e aprobată și votarea e
deschisă; o propunere respinsă și apoi editată se întoarce la organizator. Își
poate **șterge** propunerea cât timp votarea e deschisă: voturile ei se șterg și
ele, iar propunerea primește statusul `removed` și nu mai apare nicăieri. O
destinație nu poate fi ștearsă dacă alți membri au propus activități la ea sau
dacă a fost aleasă ca destinație finală; activitățile proprii ale autorului se
șterg împreună cu ea.

După închiderea votării nu se mai pot adăuga, edita, șterge sau revizui
propuneri.

### Generarea itinerariului

După ce votarea este închisă și organizatorul a ales destinația finală,
pagina `/trips/<slug>/itinerary/plan/` generează itinerarul din activitățile
aprobate ale acelei destinații.

Organizatorul poate configura:

- numărul de ore disponibile pentru activități într-o zi;
- un buget maxim al activităților pe zi;
- activitățile obligatorii, care trebuie incluse dacă respectă limitele.

Algoritmul calculează media scorurilor 1–5 pentru fiecare activitate și
selectează setul cu scorul maxim, fără suprapuneri, fără depășirea bugetului
excursiei și fără depășirea limitelor de timp și buget pe zi. Activitățile
nevalide, nevotate sau excluse sunt afișate cu motivul excluderii. Rezultatul
este inițial un draft; doar organizatorul poate aproba itinerarul final.
Momentan nu există o funcție de reordonare sau editare manuală a itemilor
după generare.

Separat de activitățile optimizate, cazarea cu cele mai multe voturi devine
finală când există un câștigător unic; la egalitate sau fără voturi, alege
organizatorul. Organizatorul poate include mai multe transferuri aprobate
pentru destinația finală. Aceste opțiuni apar într-o secțiune logistică separată
în itinerariu și în linkul read-only; nu modifică selecția activităților.

### Membrii grupului

Linkul de invitație deschis de cineva deja autentificat arată un singur buton
„Join”, fără formular de cont; cine e deja membru ajunge direct la grup și nu e
adăugat a doua oară. Un participant își poate părăsi grupul, iar organizatorul
poate elimina un membru (dar nu pe sine; organizatorul nu își poate părăsi
grupul). Cine iese pierde accesul la toate paginile grupului (404), iar
voturile și scorurile lui din grup se șterg, deci nu mai contează la rezultate.
Propunerile și cheltuielile lui rămân în grup.

### Teste

Cu baza de date pornită (`docker compose up -d db`):

```sh
uv run manage.py test
```

## Interfata (aplicatia `web`)

Stratul de UI este aplicația Django `web` și citește datele persistente prin ORM.
Datele de domeniu sunt construite din modelele din aplicația `trips`; comanda
`seed_demo_data` oferă datasetul mock folosit pentru dezvoltare.

Balances sunt calculate din `Expense` și `ExpenseShare`. Itinerarul este citit din
`Itinerary` și `ItineraryItem`; configurarea generării (ore pe zi, plafon zilnic
opțional și activități obligatorii) este păstrată în `ItineraryPlan`.
Un link read-only nou se generează prin ecranul de share. Tokenul brut este afișat
o singură dată la creare și este stocat în baza de date doar sub formă de hash.
Ecranul permite copierea URL-ului complet și revocarea linkului; generarea unuia
nou revocă automat linkul anterior. Se poate partaja doar un itinerar aprobat,
iar vizitatorul vede activitățile pe toate zilele și logistica finală, fără
voturi, cheltuieli, costuri sau notele private ale propunerilor.

Rute:

| URL                                            | Ecran                       |
| ---------------------------------------------- | --------------------------- |
| `/`                                            | Lista de excursii           |
| `/login/`                                      | Autentificare (email + parolă) |
| `/register/`                                   | Cont nou                    |
| `/trips/new/`                                  | Creare excursie (organizator), 4 pasi |
| `/join/7f3b-91ac-24de/`                        | Invitatie: cont nou         |
| `/join/7f3b-91ac-24de/signin/`                 | Invitatie: cont existent    |
| `/join/7f3b-91ac-24de/welcome/`                | Ai intrat in grup           |
| `/join/expired/`                               | Link revocat                |
| `/trips/lisbon/`                               | Overview                    |
| `/trips/lisbon/decisions/`                     | Lista deciziilor, in ordine |
| `/trips/lisbon/decisions/propose/activity/`    | Propunere activitate        |
| `/trips/lisbon/decisions/propose/destination/` | Propunere destinatie        |
| `/trips/lisbon/decisions/propose/accommodation/` | Propunere cazare          |
| `/trips/lisbon/decisions/propose/transfer/`    | Propunere transfer          |
| `/trips/lisbon/decisions/proposals/`           | Aprobare / respingere propuneri (organizator) |
| `/trips/lisbon/decisions/proposals/<tip>/<id>/edit/`   | Editare propunere proprie |
| `/trips/lisbon/decisions/proposals/<tip>/<id>/delete/` | Ștergere propunere proprie |
| `/trips/lisbon/decisions/activities/close/`    | Închidere votare (toate tipurile) |
| `/trips/lisbon/itinerary/plan/`               | Planificare și generare itinerar, cu motive |
| `/trips/lisbon/decisions/destination/`         | Vot destinatie (da/nu)      |
| `/trips/lisbon/decisions/activities/`          | Scoruri activitati (1-5)    |
| `/trips/lisbon/decisions/stay/`                | Vot cazare (o singură alegere) |
| `/trips/lisbon/decisions/transfers/`           | Vot transfer (o singură alegere) |
| `/trips/lisbon/itinerary/`                     | Itinerar pe zile            |
| `/trips/lisbon/itinerary/map/`                 | Harta zilei: cazare, opriri, traseu |
| `/trips/lisbon/itinerary/share/`               | Link read-only: creare / revocare |
| `/share/<token>/`                              | Ce vede un vizitator (doar pentru un token activ) |
| `/share/expired/`                              | Link read-only revocat      |
| `/trips/lisbon/expenses/`                      | Cheltuieli si buget cheltuit |
| `/trips/lisbon/expenses/new/`                  | Inregistrare cheltuiala     |
| `/trips/lisbon/expenses/balances/`             | Cine cui datoreaza          |
| `/trips/lisbon/members/leave/`                 | Părăsire grup (participant) |
| `/trips/lisbon/members/<id>/remove/`           | Eliminare membru (organizator) |
| `/styleguide/`                                 | Toate componentele, pe o pagina |

Structura CSS (`web/static/web/css/`):

- `tokens.css` - culori, tipografie, spatiere, raze, latimi. Singurul loc cu
  valori brute; restul fisierelor citesc doar variabile de aici.
- `base.css` - reset si stiluri de element.
- `layout.css` - shell-ul aplicatiei si grilele de pagina (`.split`, `.stack`).
- `components/*.css` - cate un fisier per componenta (buton, card, formular,
  stepper, optiune de vot, scala 1-5, timeline, etc.).
- `pages/*.css` - putinele reguli specifice unui singur ecran.
- `main.css` - singurul fisier legat în `web/templates/web/layouts/base.html`;
  importă restul în ordine.

Codul UI este grupat după scop: view-urile sunt în `web/views/`, testele în
`web/tests/`, iar paginile în subfolderele `web/templates/web/` (`accounts/`,
`invitations/`, `trips/`, `decisions/`, `planning/`, `itinerary/`, `expenses/`,
`sharing/` și `styleguide/`). Template-urile comune rămân în `layouts/` și
`partials/`.

Fotografiile lipsesc din prototip: fiecare slot `.photo--<nume>` are un gradient
in `components/photo.css`. Pentru o poza reala, pune fisierul in
`web/static/web/img/` si suprascrie regula respectiva.

Cand adaugati un ecran nou, compuneti-l din componentele existente (vezi
`/styleguide/`) si adaugati CSS nou doar daca apare cu adevarat un tipar nou.

## Comenzi Django

```sh
uv run manage.py makemigrations    # după ce modificați modelele
uv run manage.py migrate           # aplică migrările
uv run manage.py createsuperuser   # cont de admin pentru /admin
uv run manage.py startapp <nume>   # aplicație nouă; adăugați-o în INSTALLED_APPS din trip_sync/settings.py
uv run manage.py test              # rulează testele
```

## Comenzi uv

```sh
uv sync                 # aduce .venv la zi (ex. după git pull, ca editorul să vadă pachetele noi)
uv run <comandă>        # rulează o comandă în .venv
uv add <pachet>         # adaugă o dependență în pyproject.toml
uv add --dev <pachet>   # dependență doar pentru dezvoltare (ex. pytest)
uv remove <pachet>      # elimină o dependență
uv lock --upgrade       # trece pachetele la cele mai noi versiuni permise de pyproject.toml
uv tree                 # afișează arborele de dependențe
```

Nu folosiți `pip install`. Cu `uv add`, pachetul este adăugat automat în `pyproject.toml`, deci nu mai trebuie să actualizați `requirements.txt`, iar colegii îl primesc la următorul `uv run` sau `uv sync`.
