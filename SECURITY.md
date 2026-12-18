# Sicherheitslücken melden

Danke, dass du HTMLShare sicherer machen willst.

## Bitte kein öffentliches Issue

Melde eine Lücke **vertraulich** über GitHub: Reiter **Security** dieses
Repositorys → **Report a vulnerability**. Nur die Maintainer sehen die Meldung.
Ein öffentliches Issue, ein Pull Request oder ein Beitrag in Diskussionen
würde die Lücke allen zeigen, bevor es eine Korrektur gibt.

Hilfreich in der Meldung:

- betroffene Version (`/healthz` einer Instanz oder `git describe --tags`),
- was ein Angreifer tun kann und welche Rolle er dafür braucht (ohne Konto,
  Lehrkraft, Admin, Superadmin),
- Schritte zum Nachstellen, am besten auf einer eigenen Test-Instanz,
- wenn du magst: ein Vorschlag zur Korrektur.

Bitte teste nur auf Instanzen, die dir gehören oder für die du die Erlaubnis
hast. Keine Daten echter Schulen in die Meldung.

## Was dann passiert

Das Projekt wird in der Freizeit gepflegt, ohne feste Reaktionszeit. Ziel ist
eine erste Antwort innerhalb von zwei Wochen. Bestätigte Lücken werden in
einer neuen Version behoben und danach im `CHANGELOG.md` und als Security
Advisory auf GitHub veröffentlicht. Wer gemeldet hat, wird dort genannt, wenn
gewünscht.

## Unterstützte Versionen

Korrekturen gibt es nur für die **neueste Version**. Ältere Versionen
bekommen keine eigenen Korrekturen; wer betroffen ist, aktualisiert
(`docs/selfhosting/05-updates.md`).

## Was nicht hierher gehört

- Fehler ohne Bezug zur Sicherheit: als normales Issue.
- Fragen zum Betrieb einer Instanz: an die Administration dieser Instanz. Das
  Projekt betreibt keine Instanzen für andere.
- Inhalte auf einer Instanz (etwa eine fragwürdige Seite): über „Seite melden“
  an die Administration dieser Instanz.
