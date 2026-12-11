# Algoritmul de generare a itinerarului

Implementare: [`trips/itinerary_builder.py`](../trips/itinerary_builder.py).
Cerințe acoperite: FR-19, FR-20, FR-21, FR-22, R-01, R-09, R-11, R-12, NFR-04.

## Problema

Fiecare activitate are deja dată, oră de început și durată. Algoritmul nu le
mută în timp; doar **alege** care intră în itinerar:

- **maximizează** suma scorurilor de grup (scorul de grup al unei activități
  este media notelor 1–5, R-09);
- **fără suprapuneri** între activitățile alese;
- **costul total ≤ bugetul pentru activități** (R-01, NFR-04). Costul unei
  activități este costul total estimat pentru grup, iar bugetul este
  `budget_per_person × participanți`. Asta e echivalent cu „cost per persoană ≤
  buget per persoană”;
- **durata pe zi ≤ `Trip.day_hours`** (R-11). O activitate se socotește în ziua
  în care începe;
- **costul pe zi ≤ plafonul zilnic**, dacă organizatorul a setat unul (FR-21);
- **activitățile fixate (pinned) intră obligatoriu** (FR-21).

La egalitate de scor câștigă varianta mai ieftină.

## Pașii

1. **Candidați.** Se iau activitățile destinației finale. Doar activitățile
   aprobate pot fi notate (SCRUM-18, SCRUM-19), deci doar ele pot fi alese.
   Rămân pe dinafară, cu motiv:
   - cele încă în review („Awaiting the organizer’s review”);
   - cele respinse, cu motivul dat de organizator;
   - cele din afara perioadei excursiei;
   - cele aprobate, dar fără niciun scor (R-12).

   Activitățile șterse (`removed`) nu apar deloc. O activitate fixată intră
   chiar și fără scor, iar fixate pot fi doar activitățile care se pot vota.
2. **Verificarea pinilor.** Dacă două activități fixate se suprapun, sau dacă
   pinii depășesc orele unei zile, plafonul zilnic sau bugetul, build-ul se
   oprește. Organizatorul primește un mesaj care spune ce pin trebuie scos.
3. **Blocuri.** Candidații se grupează pe zile. Două zile se unesc într-un
   singur bloc doar dacă o activitate trece de miezul nopții și se suprapune
   cu una din ziua următoare. Blocurile se influențează între ele doar prin
   buget.
4. **Programare dinamică per bloc** (*weighted interval scheduling*).
   Activitățile se sortează după ora de final. `fills[k]` reține toate
   variantele nedominate de a umple blocul cu primele `k` activități. Fiecare
   variantă are scor, minute pe zi, cost pe zi și activitățile alese. Pentru
   activitatea `k` sunt două opțiuni:
   - **o sari**, dacă nu e fixată;
   - **o adaugi** la o variantă din `fills[p(k)]`, unde `p(k)` este numărul de
     activități care se termină înainte să înceapă ea. Variantele care
     depășesc orele, plafonul zilnic sau bugetul se aruncă.

   O variantă e dominată dacă alta are scor cel puțin la fel de mare și nu
   folosește mai mult timp sau bani în nicio zi.
5. **Rucsac cu alegere multiplă.** Se alege câte o variantă din fiecare bloc,
   cu suma costurilor ≤ buget. Se păstrează doar frontiera Pareto: pentru
   fiecare cost, varianta care are scor mai mare decât toate variantele mai
   ieftine. Rezultatul este ultima variantă de pe frontieră: scorul maxim, la
   costul minim.
6. **Motive (FR-22).** O activitate inclusă primește scorul și numărul de
   voturi, sau „Pinned by the organizer”. Pentru o activitate exclusă se
   verifică, în ordine:
   1. se suprapune cu o activitate aleasă (e numită, cu scorul ei);
   2. ar depăși orele zilei;
   3. ar depăși plafonul zilnic;
   4. ar depăși bugetul.

   Scorurile sunt pozitive, deci soluția optimă nu mai are loc pentru nicio
   activitate sărită. Prin urmare, orice activitate exclusă încalcă cel puțin
   una dintre aceste condiții și are mereu un motiv concret.
7. **Salvare.** Într-o singură tranzacție:
   - itemii vechi sunt înlocuiți;
   - motivele excluderilor se salvează în `Itinerary.excluded`;
   - itinerarul redevine *Draft* (aprobarea anterioară se anulează).

   Organizatorul îl aprobă apoi din pagina de build (FR-25). O activitate
   care e în itinerar nu mai poate fi ștearsă de autorul ei.

Algoritmul poate rula și cât timp votarea e deschisă; paginile spun atunci că
scorurile se mai pot schimba și că build-ul trebuie refăcut după închiderea
votării.

## Exactitate și cost

Ambii pași sunt exacți, deci rezultatul este optimul, nu o aproximare.
Testele compară rezultatul cu o căutare exhaustivă pe instanțe aleatorii.

Costurile se calculează în cenți (numere întregi), iar scorurile ca fracții
exacte, deci nu apar erori de rotunjire. Bugetul se rotunjește în jos la cent.

Numărul de variante păstrate rămâne mic datorită dominanței și suprapunerilor.
Pentru câteva zeci de activități, generarea durează milisecunde (NFR-03).

## Unde se folosește

- `/trips/<slug>/decisions/constraints/` (doar organizatorul): pini, plafon
  zilnic, ore pe zi; butonul „Save & build the itinerary” rulează algoritmul.
- `/trips/<slug>/itinerary/build/` (toți membrii): ce a intrat, ce a rămas
  pe dinafară și de ce. Organizatorul poate aproba itinerarul de aici.
- `uv run manage.py seed_demo_data` construiește itinerarul demo tot cu acest
  algoritm.
