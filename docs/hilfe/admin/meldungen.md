---
titel: Meldungen bearbeiten
rolle: admin
routen: ["/admin/meldungen"]
nur_superadmin: false
stand: 2026-12-20
---

Über „Seite melden“ kann jeder eine öffentliche Freigabe melden, die er für bedenklich hält, zum Beispiel wegen Betrug, rechtswidriger Inhalte oder persönlicher Daten. Die Meldungen landen unter Admin → **Meldungen**. Dort entscheidest du, was passiert.

Eine Meldung sperrt nichts von selbst. Erst wenn du eine Freigabe sperrst, zeigt ihre Adresse eine Hinweisseite.

## Wer Meldungen sieht

| Rolle | Sieht und bearbeitet |
|---|---|
| Superadmin | alle Meldungen, bei Gruppen mit dem Namen der Gruppe |
| Admin | bei Gruppen nur die Meldungen zu Freigaben der eigenen Gruppe |

Dafür braucht das Konto das Recht **Meldungen bearbeiten und Freigaben sperren**. Admins haben es in der Vorgabe. Ein Superadmin kann es einer Gruppe unter Gruppen → **Regeln** nehmen. Mehr dazu unter [Rollen und Rechte](rollen-und-rechte.md).

Gibt es offene Meldungen, steht am Menüpunkt **Meldungen** eine rote Zahl. Eine Mail je Meldung gibt es nicht. Die Tagesmail an die Superadmins nennt die Zahl der offenen Meldungen (siehe [Konfiguration](konfiguration.md)).

## Wie jemand eine Seite meldet

Das Formular steht unter `/melden` auf der Adresse der App. Verlinkt ist es auf der Anmeldeseite, im Impressum und in der Datenschutzerklärung, in der Ordner-Ansicht einer Freigabe und in der Passwort-Abfrage.

Die meldende Person gibt die Adresse der Seite an, wählt einen Grund und beschreibt, was ihr aufgefallen ist. Eine E-Mail-Adresse für Rückfragen ist freiwillig. Sie bekommt immer dieselbe Antwort „Danke für deinen Hinweis“ und keine Mail.

![Formular „Seite melden“ ohne Anmeldung: Adresse der Seite, Grund „Betrug oder Phishing“, Beschreibung, freiwillige E-Mail-Adresse und der hervorgehobene Knopf „Meldung absenden“](../bilder/admin/meldungen-1.png)

In die hochgeladenen Seiten selbst fügt die App keinen Link ein.

## Eine Meldung bearbeiten

1. Öffne Admin → **Meldungen**. Der Reiter **Offen** zeigt je Freigabe eine Karte mit der Zahl der Meldungen, den Gründen und den Texten.
2. Klicke auf die Adresse der Seite und sieh sie dir an.

   ![Seite „Meldungen“, Reiter „Offen“: Karte zur Freigabe „Dauerlink“ der Seite „Flüsse in Deutschland“ mit zwei Meldungen, darunter der hervorgehobene Knopf „Freigabe sperren“ und „Abweisen“](../bilder/admin/meldungen-2.png)

3. Entscheide:
   - **Abweisen:** Die Meldungen zu dieser Freigabe sind erledigt, die Seite bleibt, wie sie ist. Die Lehrkraft erfährt nichts davon.
   - **Freigabe sperren:** Trage einen **Grund** ein und klicke auf **Jetzt sperren**. Den Grund sieht die Lehrkraft. Die **interne Notiz** sehen nur Admins.

![Dialog „Freigabe sperren“ mit dem Grund für die Lehrkraft, der internen Notiz und dem hervorgehobenen Knopf „Jetzt sperren“](../bilder/admin/meldungen-3.png)

Erledigte Meldungen findest du im Reiter **Erledigt**.

## Was eine Sperre bewirkt

- Die Adresse der Freigabe zeigt die Seite „Diese Seite wurde gesperrt“, ohne Grund und ohne Namen. Das gilt auch für „Eingaben speichern“ dieser Freigabe.
- **Die Adresse bleibt dieselbe.** Kürzel und Inhalt bleiben erhalten. Hebst du die Sperre auf, liefert dieselbe Adresse wieder die Seite aus.
- Die Lehrkraft bekommt eine Mail mit dem Grund; der Link darin führt zur betroffenen Zeile in ihrer Übersicht **Freigaben**. Dort und in der Freigaben-Verwaltung der Seite steht ein rotes Etikett „von der Administration gesperrt“ mit dem Grund.
- Für eine gesperrte Freigabe schickt die App keine Erinnerung vor dem Ablauf.
- Die Lehrkraft kann die Freigabe löschen, aber nicht ändern und die Sperre nicht selbst aufheben.
- Solange die Sperre gilt, kann die Lehrkraft für **diese Seite** keine neue Freigabe anlegen. Das gilt auch, wenn sie die gesperrte Freigabe löscht. So bekommt die Seite nicht einfach eine neue Adresse.
- Andere Freigaben und andere Seiten der Lehrkraft sind nicht betroffen.

Zum Aufheben klickst du im Reiter **Erledigt** bei der Freigabe auf **Sperre aufheben**. Das geht auch, wenn die Lehrkraft die Freigabe inzwischen gelöscht hat; danach kann sie für die Seite wieder Freigaben anlegen.

> **Achtung:** Eine Sperre trifft eine Adresse, nicht den Inhalt. Wer denselben Inhalt als neue Seite hochlädt, bekommt dafür eine neue Adresse. Dagegen hilft nur, das Konto zu sperren (siehe [Benutzer verwalten](benutzer.md)) oder, im Ernstfall, die ganze Gruppe (siehe [Gruppen](gruppen.md)).

## Ordner-Freigaben

Auch die Freigabe eines Ordners lässt sich melden und sperren. Gesperrt ist dann die Liste des Ordners. Die Seiten darin haben eigene Adressen und bleiben erreichbar; sperre sie einzeln, wenn nötig.

## Schutz des Formulars

Das Formular ist öffentlich. Damit es niemand missbraucht:

- Von einer Adresse gehen in der Vorgabe 5 Meldungen pro Stunde. Die Zahl stellt ein Superadmin unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, Karte „Zugriffsgrenzen“, ein; für ein hinterlegtes Schulnetz gilt der Faktor.
- Zu einer Freigabe gibt es höchstens 20 offene Meldungen. Weitere werden verworfen.
- Gemeldet werden kann nur eine vorhandene, öffentliche Freigabe dieser Instanz.

## Was gespeichert wird

Je Meldung: die Freigabe, der Grund, der Text, die freiwillige Kontakt-Adresse, der Zeitpunkt und ein Prüfwert der Internet-Adresse der meldenden Person, nicht die Adresse selbst. Erledigte Meldungen löscht die App nach 90 Tagen. Offene bleiben, bis jemand sie bearbeitet. Mehr dazu unter [Datenschutz](datenschutz.md).

Sperren, Aufheben und Abweisen stehen im [Audit-Log](audit-log.md).

## Wenn etwas nicht klappt

| Was du siehst | Woran es liegt |
|---|---|
| Der Menüpunkt **Meldungen** fehlt | Deinem Konto fehlt das Recht, oder es ist für deine Gruppe gesperrt. |
| „Meldung nicht gefunden.“ | Die Meldung gehört zu einer anderen Gruppe, oder das Konto gibt es nicht mehr. |
| Jemand sagt, er habe gemeldet, aber es steht nichts in der Liste | Die Adresse war falsch, die Freigabe ist privat oder abgelaufen, oder die Grenze je Adresse war erreicht. Das Formular antwortet in allen Fällen gleich. |
| Du kannst als Admin nichts bearbeiten, oben steht ein rotes Band | Deine Gruppe ist im Lesemodus. Ein Superadmin kann die Meldung bearbeiten. |
| Die Lehrkraft hat keine Mail bekommen | Der Mailversand ist nicht eingerichtet oder gestört. Das Etikett an der Freigabe sieht sie trotzdem. |
