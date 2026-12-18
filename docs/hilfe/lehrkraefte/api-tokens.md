---
titel: API-Tokens
rolle: lehrkraefte
routen: []
stand: 2026-12-15
oeffentlich: true
braucht: api_tokens_enabled
---

Ein API-Token ist ein Schlüssel, mit dem ein Werkzeug in deinem Namen mit HTMLShare arbeitet, ohne dass du dich im Browser anmeldest. Das brauchst du nur, wenn du Seiten automatisch hochladen willst, etwa aus einem Skript, aus GitHub Actions oder mit Claude Code. Für den normalen Unterrichtsalltag brauchst du keinen Token.

Die Tokens stehen oben im Menü unter **KI & Verbindungen**, im Abschnitt **API-Tokens**. Siehst du den Menüpunkt nicht, ist die Funktion an eurer Instanz ausgeschaltet oder für dein Konto nicht freigegeben. Neue Tokens legst du nur im Expertenmodus an – siehe [Standard- und Expertenmodus](modus.md).

## Wie lege ich einen Token an?

1. Klick oben im Menü auf **KI & Verbindungen** und scroll zum Abschnitt **API-Tokens**.
2. Trag unter **Neuen Token anlegen** eine **Bezeichnung** ein, an der du den Zweck erkennst, zum Beispiel „Skript Wochenplan“.
3. Wähl die **Gültigkeit**: **30 Tage**, **90 Tage**, **1 Jahr**, **Unbegrenzt** oder **Eigenes Datum**. Welche Laufzeiten möglich sind, kann die Administration begrenzen.
4. Haken unter **Scopes** an, was der Token dürfen soll (siehe unten).
5. Klick auf **Token erstellen**.
6. Kopier den angezeigten Token sofort mit **Kopieren** und leg ihn sicher ab.

![Abschnitt „API-Tokens“ der Seite „KI & Verbindungen“ mit dem Formular „Neuen Token anlegen“: Bezeichnung, Gültigkeit, Liste der Scopes und Knopf „Token erstellen“](../bilder/lehrkraefte/api-tokens-1.png)

> **Achtung:** Der Token wird nur dieses eine Mal angezeigt. Hast du ihn verloren, widerrufst du ihn und legst einen neuen an.

## Was sind Scopes?

Scopes sind die einzelnen Rechte eines Tokens. Gib einem Token nur, was er wirklich braucht – fällt er in falsche Hände, ist der Schaden kleiner.

| Scope | erlaubt |
| --- | --- |
| `pages:read` | Seiten auflisten und lesen |
| `pages:write` | Seiten anlegen, ändern, löschen |
| `pages:upload` | nur eine neue Version hochladen |
| `folders:read`, `folders:write` | Ordner lesen bzw. anlegen, ändern, löschen |
| `tags:read`, `tags:write` | Tags lesen bzw. anlegen, ändern, löschen |
| `stats:read` | Statistik abrufen |

Welche Scopes du auswählen kannst, legt die Administration fest. Steht dort „Deine Rolle hat aktuell keine Scopes zugewiesen“, frag deine Administration.

> **Tipp:** Soll ein Skript nur eine bestehende Seite aktualisieren, reicht `pages:upload`.

## Wie benutze ich den Token?

Das Werkzeug schickt den Token bei jedem Aufruf im Kopf der Anfrage mit:

`Authorization: Bearer sk_…`

Fertige Beispiele zum Kopieren (neue Seite hochladen, neue Version, Seiten auflisten, GitHub Actions) stehen auf der Seite unter **Beispiel-Aufrufe** – ein Klick klappt den Abschnitt auf.

Seiten, die über die API angelegt werden, sind zunächst privat. Die Freigabe stellst du im Dashboard ein oder gibst sie beim Hochladen ausdrücklich mit an.

## Wie sehe ich, was meine Tokens tun?

Die Tabelle **Bestehende Tokens** zeigt je Token Name, Anfang des Schlüssels, Scopes, Zahl der Aufrufe, letzte Nutzung, **Gültig bis** und Status.

## Wie widerrufe ich einen Token?

Klick in der Zeile auf **Widerrufen**. Der Token funktioniert sofort nicht mehr. Tu das immer, wenn

- du den Token nicht mehr brauchst,
- er versehentlich in einem Chat, einer Mail oder einem öffentlichen Repository gelandet ist,
- ein Gerät verloren ging, auf dem er gespeichert war.

## Was passiert, wenn ein Token abläuft?

Das Werkzeug bekommt keinen Zugriff mehr, bis du einen neuen Token einträgst. Damit dich das nicht überrascht:

- Die Karte **API-Tokens** in der linken Leiste des Dashboards zeigt Tokens, die in den nächsten 14 Tagen ablaufen.
- Ist die Ablauf-Erinnerung eingeschaltet, bekommst du vorher eine E-Mail. Abschalten kannst du sie im [Profil](profil.md) unter **Benachrichtigungen**.

## Token oder KI-Assistent verbinden?

Für claude.ai und ChatGPT brauchst du keinen Token: Die Verbindung läuft über eine Anmeldung im Browser. Einen Token brauchst du für Claude Code mit festem Schlüssel und für eigene Skripte. Beides steht unter [KI](ki.md).

## Was noch auf dieser Seite steht

- **Mit KI-Assistenten verbinden** und **Verbundene Apps** – siehe [KI](ki.md).
- **Verbundene Partner-Apps** – siehe [SCORM-Pakete](scorm.md).
