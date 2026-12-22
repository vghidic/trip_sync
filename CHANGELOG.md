# Changelog

## Unreleased

### Added

- Partajarea funcțională a itinerariului aprobat prin link read-only:
  copierea URL-ului complet, revocarea linkului, înlocuirea lui cu un token nou
  și afișarea tuturor zilelor fără date private.
- Algoritm exact de generare a itinerariului în aplicația `planner`:
  - calculează media scorurilor activităților;
  - maximizează scorul total fără suprapuneri;
  - respectă bugetul total al excursiei;
  - respectă orele disponibile într-o zi;
  - acceptă buget zilnic și activități obligatorii;
  - afișează motivele pentru activitățile excluse;
  - salvează rezultatul ca draft în `Itinerary` și `ItineraryItem`;
  - permite organizatorului să aprobe itinerarul final.
- Modelul `ItineraryPlan` pentru configurația algoritmului: ore pe zi,
  buget zilnic, activități obligatorii, utilizatorul și timpul ultimei generări.
- Finalizarea logisticii excursiei, fără să intre în algoritmul activităților:
  cazarea cu cele mai multe voturi devine finală dacă are câștigător unic;
  organizatorul rezolvă egalitatea/lipsa voturilor și poate selecta mai multe
  transferuri aprobate pentru destinația finală.
- Cazarea și transferurile finale sunt afișate într-o secțiune separată a
  itinerariului membrilor și a linkului read-only; costurile nu sunt expuse
  vizitatorilor.
- În `ItineraryPlan.excluded` se păstrează snapshot-ul explicațiilor pentru
  activitățile excluse la ultima generare.
- Teste dedicate pentru algoritm și pentru generatorul legat de Django.
- Membrii grupului (SCRUM-11, 12, 13), în `web/views/members.py`:
  - **Alăturare:** un utilizator autentificat care deschide linkul de invitație
    vede un buton „Join” în loc de formularul de cont; un membru existent e
    trimis direct la grup și nu e adăugat a doua oară.
  - **Părăsire grup:** `/trips/<slug>/members/leave/`, cu pagină de confirmare.
    Organizatorul nu își poate părăsi grupul.
  - **Eliminare membru:** `/trips/<slug>/members/<id>/remove/`, doar pentru
    organizator și nu asupra lui însuși.
  - La ieșire se șterg voturile și scorurile persoanei din acel grup.
  - Pe Overview, lista de prieteni are „Remove” (organizator) și „Leave group”
    (participant).
- Teste: `web/tests/test_members.py`.

- Comanda idempotentă `uv run manage.py seed_demo_data` pentru datasetul mock
  comun al echipei.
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

- Aprobare și respingere de propuneri de către organizator (SCRUM-17), pentru
  toate tipurile. Respingerea cere un motiv, iar propunerea respinsă rămâne
  vizibilă membrilor cu statusul „Rejected” și motivul.
- Editarea și ștergerea propriilor propuneri (SCRUM-16) cât timp votarea e
  deschisă. Editarea e posibilă până la aprobare; o propunere respinsă și
  editată revine în așteptare. Ștergerea șterge și voturile.
- Propuneri și vot pentru cazare și transfer: fiecare membru alege o singură
  opțiune aprobată per destinație (`/decisions/stay/`, `/decisions/transfers/`);
  ambele tipuri de propuneri sunt asociate orașului.
- Câmpul `rejection_reason` pe toate cele patru tipuri de propuneri (migrarea
  `0005_proposal_rejection_reason`).

### Changed

- Itinerarul, harta, cheltuielile, balanțele, linkul read-only, constrângerile
  și pagina de generare a itinerarului cer acum ca utilizatorul să fie membru
  al grupului (404 altfel), ca restul paginilor grupului (R-04).

- Doar propunerile aprobate pot fi votate (SCRUM-18, SCRUM-19); o activitate
  are nevoie și ca destinația ei să nu fie respinsă sau ștearsă.
- Pagina deciziilor arată toate cele patru tipuri de propuneri, inclusiv pe cele
  respinse, iar închiderea votării acoperă și cazarea și transferul.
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

### Fixed

- Balanțele nu mai crapă când cineva care a plătit sau datorează a ieșit din grup.

- `settings.py` citește acum `.env`, la fel ca `docker compose`. Înainte,
  Django folosea parola implicită `trip_sync` în timp ce containerul era creat
  cu parola din `.env`, iar `migrate` eșua cu „password authentication failed”.
- `web/templates/web/trips/new_trip_when.html` avea sintaxa stricată (`{% if %}`
  rupt pe mai multe linii), iar pașii din `ui_data` nu aveau template-uri,
  deci fluxul de creare crăpa după primul pas.

### Removed

- `web/demo_data.py`, care conținea dicționarele statice ale prototipului.
- Modelul nefolosit `ItineraryConstraint` și pagina veche de constrângeri.
  Configurarea generatorului rămâne în `ItineraryPlan`, cu buget maxim doar pe zi.

### Upgrade notes

După actualizare, aplicați migrațiile și recreați datasetul mock doar dacă aveți
o bază locală nouă:

```sh
uv run manage.py migrate
uv run manage.py seed_demo_data
```
