# TripSync – Requirements Document

|                   |                                                                       |
| ----------------- | --------------------------------------------------------------------- |
| **Produs**        | TripSync - Planificator colaborativ de excursii                       |
| **Product Owner** | Ghidic Vladislav                                                      |
| **Scrum Master**  | Oprea Marina                                                          |
| **Echipa**        | Oprea Marina, Ghidic Vladislav, Suciu Delia Bianca, Stoian Robert Alin |
| **Versiune**      | Implementare curentă                                                  |
| **Data**          | 22/12/2026                                                            |

## Istoric implementare

| Data | Autor | Commit / PR | Modificări |
| ---- | ----- | ----------- | ---------- |
| 14/10/2026 | vghidic | `bf4ac6a` | Inițializarea repository-ului. |
| 16/10/2026 | Vladislav Ghidic | `111e7e1` | Configurarea proiectului și prima versiune a documentului de cerințe. |
| 19/10/2026 | Vladislav Ghidic | `436ebc0` | Reformularea cerințelor și completarea cazurilor de utilizare. |
| 19/10/2026 | Vladislav Ghidic | `205a2fe` | Adăugarea Scrum Masterului și completarea echipei în document. |
| 19/10/2026 | Vladislav Ghidic | `416bd9d` | Corecții și completări în documentul proiectului. |
| 20/10/2026 | Vladislav Ghidic | `889e3d5`, `1be87ef`, `3cc9dd7` | Rafinarea cerințelor, use-case diagramelor și corecțiile documentului. |
| 04/11/2026 | Vladislav Ghidic | `28a49db` | Crearea prototipului UI, rute și stiluri. |
| 15/11/2026 | marinaoprea | `f1f61f8` | Implementarea schemei excursiei și a UI-ului pentru bugetul comun. |
| 15/11/2026 | marinaoprea | `f74ed23` | Înlocuirea datelor mock statice cu obiecte persistente în baza de date și adăugarea testelor inițiale. |
| 15/11/2026 | marinaoprea | `721c4a2` | Actualizarea documentației proiectului. |
| 15/11/2026 | marinaoprea | `619c2a1` | Adăugarea diagramei bazei de date. |
| 16/11/2026 | Suciu Delia Bianca | `acaba01` | Implementarea autentificării: înregistrare, login și logout. |
| 16/11/2026 | Suciu Delia Bianca | PR #1 / `90b9338` | Integrarea autentificării în ramura `main`. |
| 16/11/2026 | Stoian Robert Alin | `e7b7c98` | Crearea excursiilor în patru pași, destinație, date, buget și invitații. |
| 16/11/2026 | Stoian Robert Alin | PR #2 / `f3acbe1` | Integrarea creării excursiilor în ramura `main`. |
| 06/12/2026 | marinaoprea | `12e2bf1` | Prima integrare a formularelor de propuneri cu baza de date. |
| 06/12/2026 | marinaoprea | `0c90b32` | Limitarea datelor activităților la perioada excursiei și uniformizarea UI-ului. |
| 06/12/2026 | marinaoprea | `3795cca` | Voturi pentru destinații și activități; aprobarea finală limitată la organizator. |
| 06/12/2026 | marinaoprea | `8a6342c` | Reorganizarea repository-ului pe aplicații, view-uri, teste și template-uri semantice. |
| 06/12/2026 | marinaoprea | `c87f59c` | Actualizarea changelog-ului, README-ului și documentației. |
| 06/12/2026 | Marina Oprea | PR #3 / `5197684` | Integrarea propunerilor și voturilor pentru destinații și activități în `main`. |
| 07/12/2026 | Ghidic Vladislav | `b57ae81` | Verificări și corecții suplimentare înainte de integrarea următoarei funcționalități. |
| 09/12/2026 | Suciu Delia Bianca | `0c0a0d8` | Aprobare și respingere; editare, ștergere; voturi pentru cazare și transfer. |
| 09/12/2026 | Suciu Delia Bianca | PR #4 / `28798a3` | Integrarea ciclului de aprobare și votare în ramura `main`. |
| 11/12/2026 | Ghidic Vladislav | `502c31d`, `2629236` | Depanarea integrării dintre ramura algoritmului și ramura principală. |
| 12/12/2026 | Stoian Robert Alin | `778b185` | Alăturarea, părăsirea și eliminarea membrilor grupului. |
| 12/12/2026 | Stoian Robert Alin | PR #5 / `c4dffa3` | Integrarea administrării membrilor în ramura `main`. |
| 14/12/2026 | vladghidic23 | `9e6426e` | Corecții finale identificate în implementarea algoritmului și itinerariului. |
| 14/12/2026 | Ghidic Vladislav | `6699aa5`, `a448d34` | Integrarea ramurii `algo` și lansarea PR #6 cu algoritmul de selecție. |

Istoric verificat pe ramura `main` și împărțit pe pași individuali. Autorul și
data provin din istoricul Git; PR-urile sunt menționate acolo unde merge-ul a
integrat întreaga funcționalitate.


Schema bazei de date este documentată în
[database_schema.md](database_schema.md).

## 1. Scopul documentului

Documentul descrie problema abordată de TripSync, utilizatorii, cerințele funcționale și nefuncționale, obiectivul produsului și funcționalitățile sub forma unui Use Case Diagram. Este documentul de bază din care se derivă User Stories și Product Backlog-ul.

## 2. Descrierea problemei

Organizarea unei excursii în grup este un proces haotic și time-consuming. Dacă nu există o persoană care dorește să organizeze grupul, deciziile se amână, iar discuțiile se pierd între mesaje.

**Cine are problema.** Grupuri de prieteni (4+ persoane) care vor să plece împreună într-o excursie.

**Cum se rezolvă astăzi.** Prin chat-uri de grup, sondaje și fișiere Excel.

**Ce nu funcționează:**

- ideile și propunerile se pierd în conversații lungi;
- preferințele membrilor nu sunt luate în calcul în mod egal, iar decizia o impune cel mai activ din grup;
- bugetul se depășește pentru că nimeni nu stă să calculeze totalul activităților alese;
- nu este clar cine a plătit ce și cine cui datorează bani.

**Ce aduce TripSync.** O aplicație în care grupul propune destinații și activități, votează, iar sistemul selectează automat setul de activități care maximizează preferințele grupului fără a depăși bugetul.

## 3. Product Goal

Un grup de prieteni poate decide rapid și echitabil ce activități include într-o excursie, ținând cont de preferințele tuturor și fără a depăși bugetul comun.

## 4. Utilizatori

| Rol             | Descriere                                                                            | Drepturi principale                                                                                                                                                                        |
| --------------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Organizator** | Utilizatorul care creează grupul. Este responsabil de cadrul excursiei.              | Creează grupul, setează bugetul, data și durata, invită participanți, aprobă/respinge propuneri, închide votarea, generează și aprobă itinerarul. Are și toate drepturile Participantului. |
| **Participant** | Membru al unui grup, înregistrat și autentificat.                                    | Propune destinații și activități, votează, vede itinerarul, înregistrează cheltuieli, vede soldurile, generează link read-only pentru vizitatori.                                          |
| **Vizitator**   | Persoană care primește un link read-only. Nu are cont și nu este membru al grupului. | Vede doar itinerarul final.                                                                                                                                                                |

## 5. Reguli

| ID   | Regula                                                                                                                                                                    |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R-01 | Costul total al activităților selectate de algoritm nu poate depăși bugetul grupului. Costul unei activități este împărțit egal per persoană.                             |
| R-02 | Scorul de preferință este un număr întreg între 1 și 5.                                                                                                                   |
| R-03 | Un participant are cel mult un vot curent pentru fiecare destinație și activitate, respectiv o opțiune de cazare și transfer per destinație; își poate modifica alegerea până la închiderea votării. |
| R-04 | Doar membrii unui grup pot vedea și modifica datele grupului.                                                                                                             |
| R-05 | Doar Organizatorul poate invita participanți, închide votarea, aproba itinerarul final și elimina membri.                                                                 |
| R-06 | Un Participant poate genera un link read-only pentru Vizitatori, dar acesta oferă acces doar la itinerarul aprobat, fără solduri, costuri individuale sau date personale. |
| R-07 | Fluxul unei activități este: _Propusă → Aprobată/Respinsă → Votată → Selectată/Exclusă_.                                                                                  |
| R-08 | Destinațiile se votează prin **da/nu**, activitățile prin **scor 1–5**, iar cazările și transferurile prin alegerea unei opțiuni per destinație. |
| R-09 | Scorul de grup al unei activități se calculează ca medie a scorurilor.                                                                                                    |
| R-10 | Votarea nu se poate modifica după închidere.                                                                                                                              |
| R-11 | Durata totală a activităților selectate nu poate depăși numărul de ore pe zile propuse. Numărul de ore dintr-o zi este setat de Organizator.                              |
| R-12 | O activitate fără niciun scor nu este luată în calcul de algoritm.                                                                                                        |
| R-13 | Destinația aleasă este cea cu cele mai multe voturi. În caz de egalitate decide Organizatorul.                                                                            |

## 6. Cerințe funcționale

Prioritate: **M** = Must, **S** = Should, **C** = Could.

### 6.1 Cont

| ID    | Cerința                                              | Prioritate |
| ----- | ---------------------------------------------------- | ---------- |
| FR-01 | Utilizatorul se poate înregistra cu email și parolă. | M          |
| FR-02 | Utilizatorul se poate autentifica și deconecta.      | M          |

### 6.2 Grup

| ID    | Cerința                                                                        | Prioritate |
| ----- | ------------------------------------------------------------------------------ | ---------- |
| FR-03 | Organizatorul poate crea un grup (nume, descriere).                            | M          |
| FR-04 | Organizatorul poate seta data și durata excursiei.                             | M          |
| FR-05 | Organizatorul poate seta bugetul total al excursiei.                           | M          |
| FR-06 | Organizatorul poate invita participanți prin link sau email.                   | M          |
| FR-07 | Un utilizator se poate alătura unui grup pe baza invitației.                   | M          |
| FR-08 | Un participant poate părăsi grupul, iar Organizatorul poate elimina un membru. | C          |
| FR-09 | Un utilizator poate genera și revoca un link read-only pentru Vizitatori.      | S          |

### 6.3 Propuneri

| ID    | Cerința                                                                                     | Prioritate |
| ----- | ------------------------------------------------------------------------------------------- | ---------- |
| FR-10 | Participantul poate propune o destinație.                                                   | S          |
| FR-11 | Participantul poate propune o activitate (destinație, nume, cost estimat, durată, dată și oră). | S          |
| FR-12 | Participantul poate edita sau șterge propriile propuneri, cât timp votarea nu este închisă. | S          |
| FR-13 | Organizatorul poate aproba, respinge sau elimina o propunere.                               | S          |

### 6.4 Votare

| ID    | Cerința                                                                | Prioritate |
| ----- | ---------------------------------------------------------------------- | ---------- |
| FR-14 | Participantul poate vota da/nu o destinație.                           | S          |
| FR-15 | Participantul poate acorda un scor 1–5 unei activități.                | M          |
| FR-16 | Participantul își poate modifica votul, scorul sau opțiunea de cazare/transfer înainte de închiderea votării. | S          |
| FR-17 | Membrii văd rezultatele agregate; Organizatorul poate vedea toate buletinele individuale. | S          |
| FR-18 | Organizatorul poate închide votarea pentru destinații, activități, cazări și transferuri. | C          |
| FR-30 | La destinația finală, cazarea cu cele mai multe voturi devine finală; organizatorul rezolvă egalitatea/lipsa voturilor și selectează unul sau mai multe transferuri aprobate. | S |

### 6.5 Algoritm de selecție

| ID    | Cerința                                                                                                           | Prioritate | Stare |
| ----- | ----------------------------------------------------------------------------------------------------------------- | ---------- | ----- |
| FR-19 | Sistemul calculează scorul de grup pentru fiecare activitate.                                                     | M          | Implementată |
| FR-20 | Generarea setului optim de activități care maximizează scorul total în limita bugetului și a timpului disponibil. | M          | Implementată |
| FR-21 | Organizatorul poate seta activități obligatorii, ore disponibile pe zi și un buget maxim pe zi.                   | C          | Implementată |
| FR-22 | Participantul poate vedea motivul includerii sau excluderii fiecărei activități.                                  | S          | Implementată |

### 6.6 Itinerar

| ID    | Cerința                                                         | Prioritate | Stare |
| ----- | --------------------------------------------------------------- | ---------- | ----- |
| FR-23 | Participantul poate vedea itinerarul distribuit pe zile.        | S          | Implementată |
| FR-24 | Organizatorul poate reordona și edita manual itinerarul.        | S          | Neimplementată |
| FR-25 | Organizatorul poate aproba itinerarul final.                    | S          | Implementată |
| FR-26 | Vizitatorul poate vedea itinerarul aprobat prin link read-only. | S          | Implementată |

### 6.7 Buget și cheltuieli

| ID    | Cerința                                                                                               | Prioritate |
| ----- | ----------------------------------------------------------------------------------------------------- | ---------- |
| FR-27 | Participantul poate înregistra o cheltuială plătită de el (sumă, descriere, participanții implicați). | C          |
| FR-28 | Participantul poate vedea bugetul cheltuit și cel rămas.                                              | C          |
| FR-29 | Participantul poate vedea cât datorează și cui (sold per persoană).                                   | C          |

## 7. Cerințe nefuncționale

| ID     | Categorie       | Cerința                                                                                            |
| ------ | --------------- | -------------------------------------------------------------------------------------------------- |
| NFR-01 | Securitate      | Parolele sunt stocate hash. Accesul la datele unui grup este permis doar membrilor.                |
| NFR-02 | Securitate      | Linkurile de invitație și linkurile read-only sunt tokenuri aleatorii și pot fi revocate.          |
| NFR-03 | Performanță     | Generarea itinerarului să fie rapidă.                                                              |
| NFR-04 | Corectitudine   | Bugetul nu este niciodată depășit de rezultatul algoritmului.                                      |
| NFR-05 | Utilizabilitate | Interfața este utilizabilă pe telefon.                                                             |
| NFR-06 | Persistență     | Datele sunt păstrate între sesiuni într-o bază de date.                                            |
| NFR-07 | Testabilitate   | Logica algoritmului este separată de interfață și acoperită de teste unitare.                      |
| NFR-08 | Mentenabilitate | Codul respectă convențiile stabilite de echipă, iar modificările trec prin Pull Request cu review. |

## 8. Use Case Diagram

Diagrama de mai jos prezintă actorii și cazurile de utilizare. Relațiile de generalizare dintre actori sunt: **Organizator → Participant** (Organizatorul moștenește tot ce poate face Participantul) și **Participant → Vizitator** (Participantul poate vedea tot ce vede Vizitatorul).

```mermaid
flowchart LR
    subgraph Users
      V["Vizitator"]
      P["Participant"]
      O["Organizator"]
    end

    subgraph TripSync
        PUC1("Înregistrare / Autentificare")
        OUC1("Înregistrare / Autentificare")

        subgraph Admin
          UC2("Creare grup")
          UC3("Setare buget, dată, durată")
          UC4("Invitare participanți")
          UC8("Aprobare / respingere propunere")
          UC11("Închidere votare")
          UC15("Editare manuală itinerar")
          UC16("Aprobare itinerar final")
          UC22("Eliminare membru")
          UC25("Setare constrângeri")
        end

        subgraph Algoritm
          UC12("Generare itinerar optim")
          UC13("Calcul scor grup")
        end

        UC5("Alăturare la grup")
        UC6("Propunere destinație")
        UC7("Propunere activitate")
        UC9("Votare destinație")
        UC14("Vizualizare motiv includere / excludere propunere")
        UC17("Vizualizare itinerar")
        UC18("Înregistrare cheltuială")
        UC19("Vizualizare sold per persoană")
        UC20("Generare link read-only")
        UC21("Părăsire grup")
        UC23("Editare / ștergere propunere")
        UC24("Vizualizare rezultate vot")
        UC26("Vizualizare buget cheltuit / rămas")
        UC27("Revocare link")
    end

    V --> UC17
    P --> PUC1
    O --> OUC1
    OUC1 --> UC2
    PUC1 --> UC5
    UC2 --> UC3 & UC5 & UC4 & UC8 & UC11 & UC13 & UC15 & UC16 & UC22 & UC25
    UC5 --> UC6 & UC7 & UC9 & UC14 & UC17 & UC18 & UC19 & UC20 & UC21 & UC23 & UC24 & UC26 & UC27
    UC12 --> UC17
    UC13 --> UC12
    UC15 --> UC13
    UC20 --> V

```

### Descrierea cazurilor principale

| Caz de utilizare              | Actor                   | Condiții                                                 | Rezultat                                                                |
| ----------------------------- | ----------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------- |
| Creare grup                   | Organizator             | Autentificat                                             | Grup nou, utilizatorul devine Organizator.                              |
| Acordare scor activitate      | Participant             | Membru al grupului, activitate aprobată, votare deschisă | Scor 1–5 salvat sau actualizat.                                         |
| Generare itinerar optim       | Organizator             | Buget setat, activități aprobate, scoruri acordate       | Set de activități selectate, cu cost total ≤ buget, distribuit pe zile. |
| Vizualizare itinerar          | Vizitator / Participant | Itinerar aprobat (pentru Vizitator: link valid)          | Itinerar afișat read-only.                                              |
| Vizualizare sold per persoană | Participant             | Cel puțin o cheltuială înregistrată                      | Lista „cine datorează cât și cui".                                      |

## 9. Presupuneri și limitări

- Se folosește o singură denominarea valutara pe grup.
- Nu există plăți reale, aplicația doar evidențiază cine cât datorează.
- Costurile sunt introduse manual.
- Un utilizator poate face parte din mai multe grupuri.

## 10. Glosar

| Termen             | Definiție                                                       |
| ------------------ | --------------------------------------------------------------- |
| Grup               | Mulțimea utilizatorilor care organizează aceeași excursie.      |
| Propunere          | O destinație sau o activitate sugerată de un membru.            |
| Scor de preferință | Nota 1–5 acordată de un participant unei activități.            |
| Scor de grup       | Valoarea agregată a scorurilor individuale ale unei activități. |
| Buget              | Suma maximă disponibilă pentru activitățile excursiei.          |
| Itinerar           | Lista ordonată a activităților selectate, distribuite pe zile.  |
| Sold               | Diferența dintre cât a plătit și cât datorează un participant.  |

## 11. Legătura cu Product Backlog-ul

Fiecare cerință funcțională va fi asociată cel puțin unei User Stories, iar fiecare User Story unuia sau mai multor teste. Ordinea de trasabilitate (cerință → User Story → implementare → test) se construiește pornind de la identificatorii FR și NFR din acest document.
