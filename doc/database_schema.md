# Schema bazei de date

Schema reflectă modelele Django din aplicațiile `trips` și `planner`. `USER`
este tabela Django `auth_user`; câmpurile care se termină în `_id` sunt chei
străine.

Verificare efectuată la 22.12.2026 împotriva bazei PostgreSQL configurate în
`trip_sync/settings.py`:

- migrarea
  `trips.0008_remove_trip_final_transfer_trip_final_transfers`
  este aplicată;
- migrarea `planner.0001_initial` este aplicată;
- structura descrisă mai jos corespunde tabelelor și coloanelor din baza actuală;
- în PostgreSQL, câmpurile JSON sunt stocate ca `jsonb`.

```mermaid
erDiagram
    USER {
        int id PK
        string username
        string email
        string first_name
        string last_name
    }
    TRIP {
        int id PK
        string name
        string slug UK
        text description
        int organizer_id FK
        date departure_date
        date return_date
        decimal budget_per_person
        string currency
        int final_destination_id FK
        int final_accommodation_id FK
        datetime voting_closed_at
        datetime created_at
        datetime updated_at
    }
    TRIP_PARTICIPANT {
        int id PK
        int trip_id FK
        int user_id FK
        datetime joined_at
    }
    TRIP_INVITATION {
        int id PK
        int trip_id FK
        int created_by_id FK
        string email
        string token_hash UK
        datetime expires_at
        datetime accepted_at
        int accepted_by_id FK
        datetime revoked_at
        datetime created_at
    }
    DESTINATION {
        int id PK
        int trip_id FK
        string country
        string city
        text description
        string address
        string status
        text rejection_reason
        int created_by_id FK
        decimal latitude
        decimal longitude
        datetime created_at
        datetime updated_at
    }
    DESTINATION_VOTE {
        int id PK
        int destination_id FK
        int user_id FK
        boolean value
        datetime created_at
        datetime updated_at
    }
    ACTIVITY_PROPOSAL {
        int id PK
        int destination_id FK
        int proposed_by_id FK
        string name
        text description
        string status
        text rejection_reason
        decimal estimated_cost
        int duration_minutes
        datetime start_at
        decimal latitude
        decimal longitude
        datetime created_at
        datetime updated_at
    }
    ACTIVITY_SCORE {
        int id PK
        int activity_id FK
        int user_id FK
        int score
        datetime created_at
        datetime updated_at
    }
    ACCOMMODATION_PROPOSAL {
        int id PK
        int trip_id FK
        int destination_id FK
        int proposed_by_id FK
        string name
        text description
        string address
        decimal estimated_cost
        string status
        text rejection_reason
        datetime created_at
        datetime updated_at
    }
    ACCOMMODATION_VOTE {
        int id PK
        int trip_id FK
        int destination_id FK
        int accommodation_id FK
        int user_id FK
        datetime created_at
        datetime updated_at
    }
    TRANSFER_PROPOSAL {
        int id PK
        int trip_id FK
        int destination_id FK
        int proposed_by_id FK
        string name
        text description
        string route
        decimal estimated_cost
        int duration_minutes
        string status
        text rejection_reason
        datetime created_at
        datetime updated_at
    }
    TRANSFER_VOTE {
        int id PK
        int trip_id FK
        int destination_id FK
        int transfer_id FK
        int user_id FK
        datetime created_at
        datetime updated_at
    }
    TRIP_FINAL_TRANSFERS {
        int id PK
        int trip_id FK
        int transferproposal_id FK
    }
    ITINERARY {
        int id PK
        int destination_id FK
        datetime approved_at
        int approved_by_id FK
        datetime created_at
        datetime updated_at
    }
    ITINERARY_PLAN {
        int id PK
        int trip_id FK UK
        int day_hours
        decimal daily_budget
        int generated_by_id FK
        datetime generated_at
        jsonb excluded
        datetime created_at
        datetime updated_at
    }
    ITINERARY_PLAN_PINNED {
        int id PK
        int itineraryplan_id FK
        int activityproposal_id FK
    }
    ITINERARY_ITEM {
        int id PK
        int itinerary_id FK
        int activity_id FK
        datetime start_at
        int duration_minutes
        int position
        text reason
        datetime created_at
        datetime updated_at
    }
    EXPENSE {
        int id PK
        int trip_id FK
        int paid_by_id FK
        string description
        decimal amount
        string currency
        datetime occurred_at
        datetime created_at
        datetime updated_at
    }
    EXPENSE_SHARE {
        int id PK
        int expense_id FK
        int user_id FK
        decimal amount_owed
        datetime created_at
    }
    READ_ONLY_SHARE_LINK {
        int id PK
        int trip_id FK
        int created_by_id FK
        string token_hash UK
        datetime expires_at
        datetime revoked_at
        datetime created_at
    }

    USER ||--o{ TRIP : organizes
    USER ||--o{ TRIP_PARTICIPANT : joins
    TRIP ||--o{ TRIP_PARTICIPANT : has
    TRIP ||--o{ TRIP_INVITATION : sends
    USER ||--o{ TRIP_INVITATION : creates
    USER o|--o{ TRIP_INVITATION : accepts

    TRIP ||--o{ DESTINATION : proposes
    USER ||--o{ DESTINATION : proposes
    DESTINATION ||--o{ DESTINATION_VOTE : receives
    USER ||--o{ DESTINATION_VOTE : casts
    DESTINATION ||--o{ ACTIVITY_PROPOSAL : contains
    USER ||--o{ ACTIVITY_PROPOSAL : proposes
    ACTIVITY_PROPOSAL ||--o{ ACTIVITY_SCORE : receives
    USER ||--o{ ACTIVITY_SCORE : gives

    TRIP ||--o{ ACCOMMODATION_PROPOSAL : contains
    DESTINATION o|--o{ ACCOMMODATION_PROPOSAL : locates
    USER ||--o{ ACCOMMODATION_PROPOSAL : proposes
    TRIP ||--o{ ACCOMMODATION_VOTE : scopes
    DESTINATION o|--o{ ACCOMMODATION_VOTE : scopes
    ACCOMMODATION_PROPOSAL ||--o{ ACCOMMODATION_VOTE : receives
    USER ||--o{ ACCOMMODATION_VOTE : casts
    TRIP ||--o{ TRANSFER_PROPOSAL : contains
    DESTINATION o|--o{ TRANSFER_PROPOSAL : locates
    USER ||--o{ TRANSFER_PROPOSAL : proposes
    TRIP ||--o{ TRANSFER_VOTE : scopes
    DESTINATION o|--o{ TRANSFER_VOTE : scopes
    TRANSFER_PROPOSAL ||--o{ TRANSFER_VOTE : receives
    USER ||--o{ TRANSFER_VOTE : casts
    TRIP ||--o{ TRIP_FINAL_TRANSFERS : selects
    TRANSFER_PROPOSAL ||--o{ TRIP_FINAL_TRANSFERS : selected

    DESTINATION ||--o| ITINERARY : has
    USER o|--o{ ITINERARY : approves
    ITINERARY ||--o{ ITINERARY_ITEM : contains
    ACTIVITY_PROPOSAL ||--o{ ITINERARY_ITEM : scheduled
    TRIP ||--o| ITINERARY_PLAN : configures
    USER o|--o{ ITINERARY_PLAN : generates
    ITINERARY_PLAN ||--o{ ITINERARY_PLAN_PINNED : pins
    ACTIVITY_PROPOSAL ||--o{ ITINERARY_PLAN_PINNED : included_in
    TRIP ||--o{ EXPENSE : records
    USER ||--o{ EXPENSE : pays
    EXPENSE ||--o{ EXPENSE_SHARE : splits
    USER ||--o{ EXPENSE_SHARE : owes
    TRIP ||--o{ READ_ONLY_SHARE_LINK : exposes
    USER ||--o{ READ_ONLY_SHARE_LINK : creates

    TRIP o|--o| DESTINATION : final_destination
    TRIP o|--o| ACCOMMODATION_PROPOSAL : final_accommodation
```

`Trip.total_budget` nu este o coloană persistentă; este calculat ca
`budget_per_person * numărul participanților`. Destinația este opțională în
baza de date numai pentru a păstra propunerile istorice ale excursiilor fără
destinație finală; formularele noi cer asocierea la o destinație. Migrarea
`0006` leagă propunerile existente de destinația finală a excursiei, când
aceasta există, și propagă asocierea către voturi. Propunerile rămase fără
destinație rămân vizibile în contextul excursiei, dar nu pot fi votate până
când sunt editate și asociate.

Constrângerile de unicitate importante sunt: un participant per pereche
`trip/user`, un vot per pereche destinație/utilizator pentru fiecare dintre
destinații, cazări și transferuri, un scor per activitate/utilizator, un share
per cheltuială/utilizator și un singur itinerar per destinație.
`ItineraryPlan` este unic per excursie, iar legătura dintre un plan și o
activitate obligatorie este, de asemenea, unică.

În PostgreSQL, entitățile nou adăugate au denumirile fizice:

- `planner_itineraryplan`;
- `planner_itineraryplan_pinned`;
- `trips_trip_final_transfers`, care păstrează selecțiile multiple de transfer
  final ale excursiilor;
- câmpul JSON `excluded` este stocat ca `jsonb`.

`Trip.final_accommodation` păstrează o singură cazare finală. Transferurile
finale sunt o relație many-to-many; migrarea `0008` copiază selecția unică
existentă în noua tabelă înainte de eliminarea vechiului câmp.

Câmpurile `rejection_reason` există pe `Destination`, `ActivityProposal`,
`AccommodationProposal` și `TransferProposal`. Ele înregistrează motivul
organizatorului atunci când o propunere este respinsă.
