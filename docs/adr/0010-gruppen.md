# ADR 0010 — Gruppen: eine Instanz für mehrere Schulen, ohne Mandantenmodell

Datum: 2026-11-25
Status: **angenommen** (Ebene 1 und 2 freigegeben am 2026-11-25, ADR 0010)

## Kontext

ADR 0009 Punkt 6 legte fest: mehrere Schulen = getrennte Installationen. Mit
drei Instanzen wird der Betrieb aufwendig, und jede weitere Schule oder
Fortbildung bräuchte eine neue. Gesucht ist ein Weg, mehrere Personenkreise
auf einer Instanz zu führen, ohne die App zu einem
Mandantensystem umzubauen.

## Entscheidung

1. **Gruppe als Verwaltungsbereich.** Jedes Konto gehört zu genau einer
   Gruppe. Gruppenbezogen sind: Konten, Einladungen, die Sicht des Admins
   (Konten, Audit, Kennzahlen, Inhalte anderer, Partner-Zuordnungen,
   Rundmails), der Postkorb und die IServ-Anbindung.
2. **Instanzweit bleibt** alles andere: Hosts, Mail, Nutzungsbedingungen,
   Banner, Funktionsschalter, Rechte-Matrix, Speicher-Vorgabe. Nachtrag
   2026-11-25: Funktionsschalter, Grenzwerte und Fristen sind
   Vorgaben der Instanz, von denen eine Gruppe abweichen kann (Punkt 9).
3. **Rollen unverändert.** `admin` verwaltet die eigene Gruppe, `superadmin`
   alle. Kein neues Rollenmodell; ein neues Recht `system.groups`.
4. **Schalter `groups_enabled`**, Standard aus. Ohne Schalter gilt ADR 0009
   Punkt 6 weiter; getrennte Instanzen bleiben eigene
   Installationen.
5. **Einladungen tragen die Gruppe.** Ein Admin kann nur in die eigene
   Gruppe einladen; der Server erzwingt das.
6. **IServ je Gruppe**, eine Rücksprungadresse für alle. Die Gruppe steckt im
   verschlüsselten Flow-Cookie; die IServ-Kennung ist je Gruppe eindeutig.
   Eine E-Mail-Adresse bleibt instanzweit eindeutig; ein Treffer in einer
   anderen Gruppe wird abgelehnt, nicht verknüpft. Nachtrag 2026-11-25
  : Der IServ der Standardgruppe ist der der Instanz und bleibt
   in `app_settings`; bei ausgeschalteten Gruppen gilt nur er. Die
   Höchstzahl der Konten gilt auch für die IServ-Selbstanlage. Adresse und
   Zugangsdaten setzt der Superadmin, Selbstanlage, zugelassene Rollen und
   Ansprechperson der Admin der Gruppe (`admin.group_settings`).
7. **Regeln je Gruppe** (Nachtrag 2026-11-25): Der Superadmin sperrt je
   Gruppe einzelne Rechte aus dem Katalog (äußere Grenze, die weder Rolle
   noch Abweichung je Konto aufheben), setzt eine Speicher-Vorgabe und eine
   Höchstzahl der Konten. Mit eingeschalteten Gruppen ändern nur Superadmins
   Instanzweites: Matrix, Instanz-Einstellungen, Nutzungsbedingungen, Banner.
8. **Eingrenzung an einer Stelle** (`services/groups.py`) und ein Test, der
   für jede Admin-Route „eingegrenzt“ oder „bewusst global“ verlangt.
   Nachtrag 2026-12-17 (Isolationstest): Der Test gilt jetzt für **alle**
   Routen und alle Tabellen (`app/tests/test_isolation_inventory.py`),
   die Matrix der Zugriffe steht unter `app/tests/isolation/`.
9. **Einstellungen je Gruppe** (Nachtrag 2026-11-25): Der
   Superadmin gibt einer Gruppe für eine feste Liste von Einstellungen
   (`services/group_settings.py`) eigene Werte, in beide Richtungen. Ohne
   eigenen Wert gilt die Instanz. Maßgeblich ist die Gruppe des Kontos, um
   das es geht. Die Abweichungen hängen an der Datenbank-Sitzung und werden
   beim Lesen der Einstellungen zuerst gefragt; ein Test verlangt für jede
   Einstellung „je Gruppe“ oder „instanzweit“. Erscheinungsbild und Texte
   bleiben instanzweit.
10. **Kürzel der Freigaben instanzweit** (Nachtrag 2026-12-17, Isolationstest): Zufalls- und Wunschkürzel (`slug`, `custom_slug`) teilen sich
    einen Namensraum je Art (`/p/` für Seiten, `/f/` für Ordner) über alle
    Gruppen. Wählt eine Lehrkraft aus B ein Kürzel, das in A vergeben ist,
    bekommt sie „Dieser Slug ist bereits vergeben“ (409 `SLUG_TAKEN`). Das
    verrät nur, dass es das Kürzel gibt — nicht Besitzerin, Gruppe oder
    Inhalt; eine private Freigabe zeigt unter `/p/<kürzel>` Fremden dieselbe
    Antwort wie ein unbekanntes Kürzel. Getrennte Namensräume je Gruppe
    würden die Adresse um die Gruppe erweitern; das widerspricht der Regel,
    dass sich Freigabe-Adressen nie ändern, und lohnt den Umbau nicht.

## Folgen

- ADR 0009 Punkt 6 gilt nur noch für Instanzen ohne Gruppen.
- Auf einer Instanz mit Gruppen sollte die Rolle Admin keine
  Instanz-Einstellungen mehr ändern dürfen; das regelt die bestehende Matrix.
- Neue Admin-Endpunkte müssen sich zur Eingrenzung bekennen, sonst scheitert
  der Vollständigkeitstest. Seit 2026-12-17 gilt das für jede Route und jede
  Tabelle.
- Mehrere Schulen auf einer Instanz bedeuten Auftragsverarbeitung für mehrere
  Verantwortliche.

## Verworfene Alternativen

- **Weiter eine Installation je Schule** — Betrieb und Updates wachsen mit
  jeder Schule; für kurze Fortbildungen unverhältnismäßig.
- **Echtes Mandantenmodell** (Hosts, Mail, Nutzungsbedingungen, Matrix je
  Mandant) — betrifft fast jede Tabelle; der Bedarf ist nur Verwaltung und
  Anmeldung.
- **Konto in mehreren Gruppen** — Admin-Rechte je Gruppe, mehrere
  IServ-Verknüpfungen je Konto, Gruppenwechsel in der Oberfläche; kein
  aktueller Fall.
- **Gruppe aus der E-Mail-Domain ableiten** — Fortbildungskonten haben oft
  keine oder private Adressen.
