---
titel: Befristetes Konto
rolle: lehrkraefte
routen: ["/konto-abgelaufen"]
stand: 2026-11-20
oeffentlich: true
---

Manche Konten gelten nur bis zu einem Stichtag, zum Beispiel Konten aus einer Fortbildung. Diese Seite erklärt, woran du das erkennst, was am Stichtag passiert und wie du deine Seiten vorher und nachher sicherst. Die meisten Konten sind unbefristet; dann betrifft dich hier nichts.

## Woran erkenne ich, dass mein Konto befristet ist?

- **Bei der Registrierung:** Das Formular nennt das Datum („Dieses Konto gilt bis …“).
- **Im [Profil](profil.md):** In der Karte **Stammdaten** steht „Konto gültig bis …“. Fehlt die Zeile, ist dein Konto unbefristet.
- **Kurz vor dem Stichtag:** Oben auf jeder Seite erscheint ein roter Hinweis mit dem Datum und der Zahl der verbleibenden Tage. Er lässt sich nicht wegklicken. Zusätzlich bekommst du eine Mail, wenn in deinem Konto eine E-Mail-Adresse steht.

![Dashboard mit rotem Hinweis oben: „Dein Konto läuft am 30.11.2026 ab (in 10 Tagen)“ und dem Link „Jetzt Sicherung erstellen“](../bilder/lehrkraefte/befristetes-konto-1.png)

Das Datum ist der letzte Tag, an dem du das Konto normal nutzen kannst.

## Was mache ich vor dem Stichtag?

1. Klick im roten Hinweis auf **Jetzt Sicherung erstellen** (oder öffne Profil → Karte **Sicherung**).
2. Erstelle die Sicherung und lade sie herunter. Wie das geht, steht unter [Sicherung](sicherung.md).
3. Sag deiner Klasse Bescheid, wenn sie Links von dir nutzt: Nach dem Stichtag gehen sie nicht mehr.

Die Sicherung ist eine ZIP-Datei mit allen Seiten, Ordnern und Tags. Du kannst sie später in ein anderes Konto einspielen.

Brauchst du das Konto länger, frag die Administration. Nur sie kann das Datum ändern oder entfernen.

## Was passiert nach dem Stichtag?

In der Nacht nach dem Stichtag wird das Konto gesperrt:

- Deine Freigaben sind nicht mehr erreichbar. Schüler:innen sehen die Seiten nicht mehr.
- API-Tokens werden beendet, offene Sendungen im Postkorb geschlossen.
- Die App legt von sich aus eine Sicherung deiner Seiten an.

Gelöscht ist damit noch nichts.

## Wie komme ich nach dem Stichtag an meine Seiten?

1. Melde dich an wie gewohnt.
2. Du landest auf der Seite **Konto abgelaufen**. Andere Seiten der App erreichst du nicht mehr, auch die Hilfe nicht.
3. Klick auf **Sicherung herunterladen**. Fehlt der Knopf, klick zuerst auf **Sicherung erstellen** und warte einen Moment.

![Seite „Dein Konto ist abgelaufen“ mit dem Datum der Löschung, einem Hinweis der Administration und dem Knopf „Sicherung herunterladen“](../bilder/lehrkraefte/befristetes-konto-2.png)

Auf der Seite steht auch, an welchem Tag das Konto endgültig gelöscht wird. Üblich sind 90 Tage nach der Sperre; die Administration kann eine andere Frist einstellen.

Solange du keine Sicherung heruntergeladen hast, erinnert dich alle 30 Tage eine Mail, zuletzt 7 Tage vor der Löschung. Nach dem Herunterladen hören die Erinnerungen auf.

## Kann ich das Konto zurückbekommen?

Ja, bis zum Tag der Löschung. Bitte die Administration, ein neues Datum einzutragen oder die Befristung zu entfernen. Danach ist das Konto sofort wieder nutzbar, und deine Freigaben gehen wieder. API-Tokens musst du neu anlegen.

Nach der Löschung sind Konto, Seiten und Sicherungen auf dem Server weg. Dann hilft nur noch die ZIP-Datei, die du heruntergeladen hast.

## Wenn etwas nicht klappt

| Was du siehst | Was du tun kannst |
|---|---|
| Kein roter Hinweis, obwohl das Konto befristet ist | Der Hinweis erscheint erst einige Tage vor dem Stichtag (üblich: 14). Das Datum steht im Profil. |
| Im roten Hinweis fehlt „Jetzt Sicherung erstellen“ | Sicherungen sind an eurer Instanz ausgeschaltet. Nach dem Stichtag kannst du trotzdem eine Sicherung herunterladen. |
| „Dein Konto enthält keine Seiten. Es gibt nichts zu sichern.“ | Im Konto liegt nichts, was verloren gehen könnte. |
| Keine Mail bekommen | Mails gehen nur an Konten mit E-Mail-Adresse und nur, wenn die Instanz Mails verschickt. Verlass dich auf das Datum im Profil. |
| Anmelden geht nach dem Stichtag nicht | Hat dein Konto keine E-Mail und kein Passwort, frag die Administration nach einem Anmelde-Link. |
