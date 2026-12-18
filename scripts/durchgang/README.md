# Durchgang im Browser

`durchgang.py` bedient die Oberfläche im **Demo-Stack mit erfundenen Daten**
in einem echten Browser — nie in einer echten Instanz. Es ergänzt die
pytest-Suite um das, was sie nicht kann: Dialoge, Knöpfe, das Menü und die
Anmeldung mit Zwei-Faktor.

Anlass: Der Menü-Zähler aus 0.19.0 schickte Superadmins mit Zwei-Faktor in
eine Endlosschleife an `/admin/bestaetigen`. Die Suite war grün, weil sich die
Tests ohne Zwei-Faktor anmelden und die Oberfläche nie bedient wurde.

**Vor jedem Release, das die Oberfläche ändert, einmal laufen lassen.**

## Was geprüft wird

| Schritt | Aufruf-Stichwort | Inhalt |
|---|---|---|
| 1 | `system_card` | Admin → System: Karte „Zugriffsgrenzen“ mit Budget, Mail-Grenze, Meldegrenze; speichern und neu laden |
| 2 | `group_storage` | Speichergrenze in den Regeln einer Gruppe, Balken in der Gruppenliste |
| 3 | `group_lock` | Notschalter „Nur lesen“: Haken für die Standardgruppe, Etikett, Band bei der Lehrkraft, 423 beim Ändern, Meldung der Mehrfachaktion, Aufheben |
| 4 | `group_offline` | Notschalter „Offline“: öffentliche Seite zeigt 503 mit Hinweisseite, danach wieder 200 |
| 5 | `report_form` | „Seite melden“: Link auf der Anmeldeseite, vorbefülltes Formular, Dankesseite |
| 6 | `report_admin` | Admin → Meldungen: Zähler im Menü, Karte, Sperren (403 mit Hinweisseite), Etikett und Grund bei der Lehrkraft (Freigaben-Verwaltung und Übersicht `/freigaben`, dort auch bei 390 px Breite und im Dialog), Aufheben |
| 7 | `report_links` | Melde-Link in der Passwort-Abfrage und in der Ordner-Ansicht |
| 8 | `two_factor` | Zwei-Faktor für den Demo-Admin einrichten, frisch anmelden, keine Schleife, Bestätigung führt zum Ziel |

## Aufruf

Der Demo-Stack ist derselbe wie für die Hilfe-Bilder; Einrichtung siehe
`scripts/doku-screenshots/README.md`. Im Ordner des Demo-Stacks, mit dem
Stand, der geprüft werden soll (`docker compose up -d --build`):

```sh
mkdir -p out && chmod 777 out
DOKU=$(docker compose exec -T -e PYTHONPATH=/app app python - \
  < scripts/doku-screenshots/prep.py | grep '^DOKU ' | cut -c6-)
docker run --rm --network host --entrypoint python \
  -e DOKU_JSON="$DOKU" -e LANG=de_DE.UTF-8 -e LC_ALL=de_DE.UTF-8 -e LANGUAGE=de \
  -e PYTHONPATH=/scripts/doku-screenshots \
  -v "$PWD/scripts:/scripts:ro" -v "$PWD/out:/out" \
  htmlshare-doku-renderer:local /scripts/durchgang/durchgang.py
```

- Dauer: gut zwei Minuten. Der Schritt mit Zwei-Faktor wartet dreimal auf
  ein neues 30-Sekunden-Fenster, weil ein Code nur einmal gilt.
- Einzelne Schritte: Stichwort anhängen, z. B. `… durchgang.py group report`.
- Am Ende steht je Schritt `PASS` oder `FAIL` und eine Summe; bei einem
  Fehlschlag endet das Skript mit Code 1.
- Bilder liegen unter `out/durchgang/`. Scheitert ein Schritt, kommt je
  offenem Konto ein `FEHLER-<schritt>-<konto>.png` dazu.
- **Die Bilder ansehen**, auch wenn alles `PASS` meldet: Verrutschte Knöpfe
  und zu lange Beschriftungen findet nur das Auge (so in 0.23.1).

## Was das Skript anlegt und wieder aufräumt

Es legt die Seite „Durchgang Testseite“ an, schaltet die Gruppen ein und die
Demo-Gruppen an, setzt eine Speichergrenze, sperrt Gruppe und Freigabe und
richtet Zwei-Faktor für den Demo-Admin ein. Am Ende nimmt es alles zurück.
Bricht der letzte Schritt mittendrin ab, meldet er „AUFRÄUMEN NÖTIG“: Dann
ist Zwei-Faktor beim Demo-Admin noch an. Am einfachsten den Demo-Stack mit
leerer Datenbank neu aufsetzen (`docker compose down -v`, dann `up -d --build`).

## Was fehlt

- Die Hinweise zur Tagesgrenze für Mails (Benutzerliste, Rundmail-Vorschau):
  Der Demo-Stack hat keinen erreichbaren Mailserver.
- Die Sicht eines Gruppen-Admins.
- Schmale Bildschirme, außer der Freigaben-Übersicht mit gesperrter Freigabe.

Neue Oberflächen bekommen einen eigenen Schritt: Funktion mit `@step("…")`
schreiben und in `STEPS` eintragen. Das Skript findet Elemente über
`data-hs="…"` in den Vorlagen.
