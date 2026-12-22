# Hinweise zum Datenschutz

> Das ist **keine Rechtsberatung**. Die Seite nennt, was ein Betreiber klären
> muss, und wo im Projekt Vorlagen dafür liegen. Entscheiden müssen die
> Verantwortlichen vor Ort, beraten von der oder dem Datenschutzbeauftragten
> der Schule.

## Wer verantwortlich ist

Wer eine Instanz betreibt, ist für die Daten darin verantwortlich, im Sinn
der DSGVO meist die Schule oder der Schulträger. Das Projekt und seine
Entwickler sind es nicht: Sie sehen keine Daten der Instanz und betreiben
nichts für sie.

In HTMLShare stehen personenbezogene Daten von Lehrkräften (Name, Mail,
Anmeldungen, Audit-Log) und, je nach Nutzung, von Schüler:innen (Eingaben in
Seiten, wenn „Eingaben speichern“ an ist; Namen in hochgeladenen Seiten). Was
genau, mit Tabellen und Fristen, steht in der Vorlage
[`../datenschutz.md`](../datenschutz.md).

## Was vor dem Start zu klären ist

1. **Verzeichnis von Verarbeitungstätigkeiten:** Die Vorlage
   [`../datenschutz.md`](../datenschutz.md) ausfüllen. Felder mit
   `<PLATZHALTER>` sind die Angaben der Schule.
2. **Vertrag zur Auftragsverarbeitung** mit jedem, der Daten im Auftrag
   verarbeitet: dem Anbieter des Servers, dem Speicher für die Sicherung außer
   Haus, dem Mailanbieter. Steht der Server im eigenen Haus, fällt der erste weg.
3. **Datenschutzbeauftragte:r** der Schule einbeziehen, bevor Lehrkräfte
   eingeladen werden: Rechtsgrundlage, Löschfristen, Information der
   Betroffenen, Nutzungsordnung.
4. **Impressum und Datenschutzerklärung** der Instanz im Admin-Bereich
   eintragen (Admin → Einstellungen, Karte „Registrierung & Startseite“). Ohne
   Text gibt es keine Seite und keinen Link. Die Texte schreibt der Betreiber;
   das Projekt liefert keine fertigen.
5. **Nutzungsbedingungen** anpassen, die Lehrkräfte vor dem ersten Hochladen
   bestätigen ([`../hilfe/admin/nutzungsbedingungen.md`](../hilfe/admin/nutzungsbedingungen.md)).

Angaben für die Datenschutzerklärung, die nur der Betreiber kennt:

| Angabe | Wert |
|---|---|
| Verantwortliche Stelle | `<SCHULE ODER SCHULTRÄGER>` |
| Kontakt der oder des Datenschutzbeauftragten | `<DSB-KONTAKT>` |
| Anbieter des Servers und Standort | `<ANBIETER, LAND>` |
| Mailanbieter | `<ANBIETER>` |
| Speicher der Sicherung außer Haus | `<ANBIETER, LAND>` |

## Was die Software dazu beiträgt

- Keine Dienste Dritter beim Aufruf: Schriften, Skripte und Icons liegen in der
  App selbst. Der Server ruft fremde Adressen nur auf für den Mailversand,
  für IServ und GitHub, wenn eingerichtet, und für die Vorschaubilder der
  Linksammlung: Dann öffnet der Renderer die Seite, die eine Lehrkraft
  verlinkt hat (Vorgabe aus, einschaltbar unter Admin → **Einstellungen**, Karte
  „Linksammlung“). Was
  hochgeladene Seiten selbst nachladen, liegt bei ihren Autor:innen; der
  Datenschutz-Check beim Hochladen weist darauf hin.
- Getrennte Hostnamen für Oberfläche und Seiten. Hochgeladene Skripte kommen
  nicht an die Anmeldung von Lehrkräften.
- Passwörter als Argon2id-Hash, Geheimnisse in der Datenbank mit AES-256-GCM
  verschlüsselt, IP-Adressen im Audit-Log nur als Hash.
- Löschfristen, Papierkorb, befristete Konten, Ablauf von Freigaben,
  Datenschutz-Check beim Hochladen. Einstellbar im Admin-Bereich, beschrieben in
  [`../hilfe/admin/datenschutz.md`](../hilfe/admin/datenschutz.md).
- Funktionen, die Daten an andere schicken, sind aus, bis ein Admin sie
  einschaltet: Feedback, Linksammlung, KI-Assistenten über MCP, Mein Wissen,
  öffentliche Hilfe. Wer sie einschaltet, ergänzt die Datenschutzerklärung.

Die Liste ersetzt keine eigene Prüfung. Lücken und Fehler meldest du dem
Projekt wie in `SECURITY.md` beschrieben.
