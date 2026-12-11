# Changelog

## Unreleased

### Added

- Comanda idempotentă `uv run manage.py seed_demo_data` pentru datasetul mock
  comun al echipei.
- Modelul `ItineraryConstraint` și migrarea `0004_itineraryconstraint`.
- Calcularea balances din `Expense` și `ExpenseShare`.
- Construirea contextului de itinerary din `Itinerary` și `ItineraryItem`.
- Generarea de tokenuri read-only aleatorii, cu stocare hash-uită și afișare
  o singură dată la creare.
- Autentificare: `/register/` (cont nou), `/login/` (email + parolă) și
  `/logout/` (POST, butonul „Sign out” din header).
- Formularele de pe linkul de invitație (`/join/<token>/`) creează contul sau
  autentifică utilizatorul și îl adaugă ca participant dacă invitația e activă.
- Crearea unei excursii (`/trips/new/`, 4 pași): nume (obligatoriu), descriere
  și destinație (opționale), datele de plecare și întoarcere (durata rezultă din
  ele), bugetul total, moneda și numărul de persoane. Primii trei pași sunt
  validați și ținuți în sesiune; excursia se salvează la pasul de buget, cu
  utilizatorul logat ca organizator și participant.
  `budget_per_person` = buget total / persoane. Destinația introdusă la creare
  se salvează ca propunere; nu este selectată automat drept destinație finală.
- Pasul 4, invitații (FR-06): invitație pe email (câte un token per persoană,
  email trimis prin backend-ul de mail configurat), anularea unei invitații și
  linkul de grup, cu „New link” care îl revocă pe cel vechi. Ca la linkul
  read-only, tokenul brut al linkului de grup e afișat o singură dată și se
  păstrează doar hash-ul (nici în sesiune).
- Propuneri persistente pentru destinații și activități. O activitate poate fi
  asociată oricărei destinații eligibile și include data și ora din excursie.
- Votare pentru destinații (da/nu) și notare pentru activități (1–5); fiecare
  membru are un vot curent per propunere, pe care îl poate schimba până la
  închiderea votării. Membrii văd rezultatele agregate, iar organizatorul vede
  buletinele individuale.
- Generarea itinerarului (FR-19–FR-22, `trips/itinerary_builder.py`): alege
  activitățile aprobate cu suma maximă a scorurilor de grup, fără suprapuneri,
  în limita bugetului, a orelor pe zi și a plafonului zilnic, cu activitățile
  fixate incluse obligatoriu. Algoritmul este exact (programare dinamică pe zile
  + rucsac pe buget); descrierea e în `doc/itinerary_algorithm.md`.
- Pagina de constrângeri a organizatorului salvează pinii, plafonul zilnic și
  orele pe zi, apoi rulează build-ul. Dacă pinii nu încap, mesajul spune de ce.
  Se pot fixa doar activitățile care se pot vota (aprobate) la destinația
  finală. Cât timp votarea e deschisă, pagina spune că scorurile se mai pot
  schimba.
- Pagina de build arată, pentru fiecare activitate, motivul includerii sau
  excluderii, inclusiv activitățile încă în review și pe cele respinse, cu
  motivul dat de organizator. Organizatorul aprobă itinerarul de acolo (FR-25).
  Pagina de itinerar are linkul „Why these activities”.
- Migrarea `0005_itinerary_builder`: `Trip.day_hours`, câmpurile `kind`,
  `activity` și `amount` pe `ItineraryConstraint`, plus `generated_at` și
  `excluded` pe `Itinerary`. Migrarea `0006_merge_20261211_1845` o unește cu
  `0005_proposal_rejection_reason`.
- Aprobare și respingere de propuneri de către organizator (SCRUM-17), pentru
  toate tipurile. Respingerea cere un motiv, iar propunerea respinsă rămâne
  vizibilă membrilor cu statusul „Rejected” și motivul.
- Editarea și ștergerea propriilor propuneri (SCRUM-16) cât timp votarea e
  deschisă. Editarea e posibilă până la aprobare; o propunere respinsă și
  editată revine în așteptare. Ștergerea șterge și voturile.
- Propuneri și vot pentru cazare și transfer: fiecare membru alege o singură
  opțiune aprobată (`/decisions/stay/`, `/decisions/transfers/`).
- Câmpul `rejection_reason` pe toate cele patru tipuri de propuneri (migrarea
  `0005_proposal_rejection_reason`).

### Changed

- Doar propunerile aprobate pot fi votate (SCRUM-18, SCRUM-19); o activitate
  are nevoie și ca destinația ei să nu fie respinsă sau ștearsă.
- Pagina deciziilor arată toate cele patru tipuri de propuneri, inclusiv pe cele
  respinse, iar închiderea votării acoperă și cazarea și transferul.
- O activitate care e în itinerarul construit nu mai poate fi ștearsă de
  autorul ei, la fel ca o propunere aleasă ca variantă finală.
- Toate paginile cer utilizator autentificat (`LoginRequiredMiddleware`), cu
  excepția login, register, invitații și linkuri read-only.
- Destinația opțională introdusă de organizator la creare rămâne propusă și nu
  devine automat destinația finală.
- Pagina deciziilor separă destinațiile de activități; overview-ul pune în prim
  plan numele excursiei și arată următoarele decizii pentru ambele categorii.
- Formularele de activități limitează `start_at` la perioada excursiei.
  Numerele propunerilor sunt mai vizibile, iar controalele de vot/notare au
  contururi și stări de interacțiune mai clare.
- Codul view-urilor și testele sunt împărțite pe funcționalități; template-urile
  sunt organizate în subfoldere după scop. Pagina organizatorului precizează
  că lista de propuneri este momentan read-only.
- Lista de pe `/` arată doar excursiile la care participă utilizatorul logat
  (R-04), cu numele excursiei; fără excursii apare un mesaj gol.
- Pașii de creare sunt acum `basics`, `when`, `budget`, `invite`.
- Linkul de invitație (`/join/<token>/`) afișează excursia invitației, nu primul
  trip din bază; un link revocat sau inexistent duce la `/join/expired/`.
- Header-ul afișează utilizatorul logat, nu organizatorul primului trip.
- UI-ul folosește date din PostgreSQL pentru trip, participanți, destinații,
  activități, itinerar, cheltuieli și balances.
- Linkurile read-only sunt validate în baza de date și verifică revocarea și
  expirarea.
- Datele mock nu mai sunt încărcate din `web/demo_data.py`.
- Paginile de constrângeri și de build cer acum calitatea de membru al
  excursiei; constrângerile și aprobarea sunt doar pentru organizator.
- `seed_demo_data` construiește itinerarul demo cu algoritmul de generare, cu 6
  ore pe zi, în loc de itemi scriși de mână. Bazele existente își păstrează
  itinerarul.
- Pagina de itinerar nu mai crapă când itinerarul lipsește sau nu are activități.

### Fixed

- `settings.py` citește acum `.env`, la fel ca `docker compose`. Înainte,
  Django folosea parola implicită `trip_sync` în timp ce containerul era creat
  cu parola din `.env`, iar `migrate` eșua cu „password authentication failed”.
- `web/templates/web/trips/new_trip_when.html` avea sintaxa stricată (`{% if %}`
  rupt pe mai multe linii), iar pașii din `ui_data` nu aveau template-uri,
  deci fluxul de creare crăpa după primul pas.

### Removed

- `web/demo_data.py`, care conținea dicționarele statice ale prototipului.

### Upgrade notes

După actualizare, aplicați migrațiile și recreați datasetul mock doar dacă aveți
o bază locală nouă:

```sh
uv run manage.py migrate
uv run manage.py seed_demo_data
```
