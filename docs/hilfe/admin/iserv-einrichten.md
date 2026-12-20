---
titel: IServ für die eigene Gruppe einrichten
rolle: admin
routen: []
stand: 2026-12-20
---

Mit dieser Anleitung richtest du ein, dass sich dein Kollegium mit dem IServ-Konto in HTMLShare anmeldet. Du legst dafür im IServ deiner Schule einen sogenannten Client an (so nennt IServ eine fremde Anwendung, die die Anmeldung nutzen darf) und trägst dessen Zugangsdaten in HTMLShare ein. Das dauert etwa zehn Minuten.

> **Die Bilder aus dem IServ sind nachgestellt.** Dein IServ sieht etwas anders aus, die Menüpunkte und Felder heißen aber gleich. Je nach IServ-Version können einzelne Felder anders heißen oder fehlen.

## Was du brauchst

- **Ein Admin-Konto in HTMLShare** für deine Gruppe. Du erkennst es am Menüpunkt Admin → **Meine Gruppe**.
- **Die Freigabe durch einen Superadmin.** Ohne sie siehst du im IServ-Dialog den Hinweis „Adresse und Zugangsdaten des IServ trägt ein Superadmin ein“. Bitte dann den Betreiber der Instanz, die Einrichtung für deine Gruppe freizugeben (siehe unten, „Für Superadmins“).
- **Zugang zur Verwaltung eures IServ.** Hast du ihn nicht, gehst du die Schritte 2 und 3 mit eurer IServ-Administration durch.
- **Eure IServ-Adresse**, zum Beispiel `https://iserv.realschule-musterstadt.example`.

## Schritt 1: Weiterleitungs-URI in HTMLShare kopieren

1. Öffne in HTMLShare Admin → **Meine Gruppe** und klicke auf **IServ**.
2. Unter „Verbindung“ steht die **Weiterleitungs-URI für IServ**. Klicke daneben auf **kopieren**.
3. Lass das Fenster offen. Du brauchst es in Schritt 4 wieder.

![Dialog „IServ“ in HTMLShare mit den leeren Feldern IServ-Adresse, Client-ID und Client-Secret; hervorgehoben ist die Zeile „Weiterleitungs-URI für IServ“ mit dem Link „kopieren“](../bilder/admin/iserv-einrichten-1.png)

## Schritt 2: Im IServ einen Client anlegen

1. Melde dich an eurem IServ an und öffne die **Verwaltung**.
2. Wähle oben **System** und dann **Single-Sign-On**.
3. Klicke auf **Hinzufügen**.

![Nachgestellte Verwaltung eines Schulservers: Seite „Single-Sign-On“ mit einer Liste vorhandener Clients; hervorgehoben ist der Knopf „Hinzufügen“](../bilder/admin/iserv-einrichten-2.png)

Das Formular „Authentifizierungs-Client hinzufügen“ hat vier Reiter. **Die Reiter lassen sich erst wechseln, wenn du einen Namen eingetragen hast.** Fülle sie der Reihe nach aus:

| Reiter | Feld | Das trägst du ein |
| --- | --- | --- |
| Allgemein | Name | frei wählbar, zum Beispiel `HTMLShare` |
| Allgemein | Vertrauenswürdig | **Ja** |
| Rechte | Gruppen oder Rollen | die Gruppe oder Rolle eures Kollegiums, zum Beispiel `Lehrer` |
| Beschränkungen | Erlaubte Grant-Typen | nur **Autorisierungs-Code** |
| Beschränkungen | Auf Scopes einschränken | alle sechs: **E-Mail**, **Gruppen**, **OpenID**, **Profil**, **Rollen**, **UUID** |
| Anwendung | Weiterleitungs-URIs | **Hinzufügen** klicken und die kopierte Weiterleitungs-URI einfügen |

![Nachgestelltes Formular „Authentifizierungs-Client hinzufügen“, Reiter „Allgemein“: Name „HTMLShare“, hervorgehoben die Auswahl „Vertrauenswürdig“ mit dem Wert „Ja“](../bilder/admin/iserv-einrichten-3.png)

Warum diese Werte?

- **Vertrauenswürdig „Ja“** erspart deinem Kollegium bei jeder Anmeldung die Rückfrage, ob HTMLShare auf das Konto zugreifen darf.
- **Gruppen oder Rollen** legen fest, wer sich überhaupt anmelden darf. Ohne Angabe dürfte es jedes IServ-Konto versuchen, also auch Schüler:innen. HTMLShare lässt zusätzlich nur zu, wer zu den „Zugelassenen IServ-Rollen und -Gruppen“ gehört (Schritt 4).
- **Die sechs Scopes** sind die Angaben, die HTMLShare vom IServ abfragen darf: Name, E-Mail-Adresse, Gruppen, Rollen und eine dauerhafte Kennung des Kontos. Fehlt „UUID“, verlieren die Konten später ihre Verknüpfung.
- **Scope für die Gruppen:** IServ hat den Scope `iserv:groups` abgekündigt. Neu angelegte Clients bekommen dafür nur noch `iserv:auth:groups:v1`. Bietet dein IServ den alten Scope nicht mehr an, stell in HTMLShare bei „Scopes“ die Auswahl auf **iserv:auth:groups:v1 (neu angelegte Clients)** und speichere. Die Zeile „Scopes“ zeigt danach genau, was im IServ freigegeben sein muss. Bestehende Anbindungen laufen unverändert weiter.

![Nachgestelltes Formular, Reiter „Beschränkungen“: bei den Grant-Typen ist nur „Autorisierungs-Code“ angehakt, hervorgehoben sind die sechs angehakten Scopes E-Mail, Gruppen, OpenID, Profil, Rollen und UUID](../bilder/admin/iserv-einrichten-4.png)

Klicke zum Schluss auf **Speichern**. Der neue Client steht jetzt in der Liste.

## Schritt 3: Client-ID und Client-Geheimnis kopieren

Die Zugangsdaten gibt es erst nach dem Speichern.

1. Klicke in der Liste auf den Namen des neuen Clients.
2. Notiere oder kopiere die **Client-ID** und das **Client-Geheimnis**.

![Nachgestellte Seite des gespeicherten Clients „HTMLShare“ mit den Zeilen Name, Vertrauenswürdig, Client-Typ, Client-ID, Weiterleitungs-URIs und Client-Geheimnis; hervorgehoben ist die Client-ID mit dem Knopf „kopieren“](../bilder/admin/iserv-einrichten-5.png)

Das Client-Geheimnis ist wie ein Passwort. Gib es nicht weiter und schicke es nicht per Mail. Der **Client-Typ** wird auf dieser Seite nur angezeigt; du musst ihn nicht einstellen.

## Schritt 4: Zugangsdaten in HTMLShare eintragen

1. Wechsle zurück zu HTMLShare in den Dialog **IServ**.
2. Trage die **IServ-Adresse** ein, mit `https://` und ohne Pfad.
3. Füge **Client-ID** und **Client-Secret** (das Client-Geheimnis) ein.
4. Prüfe das Feld **Zugelassene IServ-Rollen und -Gruppen**. Dort stehen Wörter, mit Komma getrennt. Wer im IServ eine Rolle oder Gruppe hat, deren Name eines dieser Wörter enthält, gilt als Lehrkraft. Die Vorgabe `lehrer,teacher,kollegium` passt für die meisten Schulen.
5. Entscheide, ob **Zugelassene Personen ohne Konto automatisch anlegen** an sein soll. Mit Haken bekommt jede Lehrkraft beim ersten Anmelden von selbst ein Konto in deiner Gruppe.
6. Klicke auf **Speichern**.

## Schritt 5: Verbindung prüfen und einschalten

1. Öffne den Dialog erneut und klicke unten links auf **Verbindung prüfen**. Eine grüne Meldung bestätigt, dass HTMLShare euren IServ erreicht.
2. Setze erst danach den Haken **Anmeldung über diesen IServ einschalten** und klicke auf **Speichern**.

![Unterer Teil des Dialogs „IServ“ in HTMLShare: der Haken „Anmeldung über diesen IServ einschalten“, die Anmeldeadresse der Gruppe mit QR-Code und hervorgehoben die grüne Meldung „IServ ist erreichbar und vollständig konfiguriert“ nach „Verbindung prüfen“](../bilder/admin/iserv-einrichten-6.png)

Die Prüfung testet nur, ob der IServ erreichbar ist und die Angaben vollständig sind. Ob Client-ID und Geheimnis stimmen, zeigt erst die erste echte Anmeldung. Probiere sie deshalb selbst einmal aus, bevor du die Adresse weitergibst.

## Schritt 6: Anmeldeadresse an das Kollegium geben

Unten im Dialog steht die **Anmeldeadresse der Gruppe** mit einem QR-Code. Gib sie deinem Kollegium, zum Beispiel per Mail oder als Link im IServ. Wer sie einmal öffnet, sieht danach auf der Anmeldeseite den Knopf **Mit IServ anmelden**. Der Browser merkt sich das ein Jahr lang.

Ob eure Schule zusätzlich in der Auswahl „Schule wählen“ auf der Anmeldeseite erscheint, legt der Superadmin fest.

## Wenn etwas nicht klappt

| Meldung oder Beobachtung | Was tun? |
| --- | --- |
| Im Dialog fehlen die Felder für Adresse und Zugangsdaten | Die Einrichtung ist für deine Gruppe nicht freigegeben. Bitte einen Superadmin darum. |
| Im IServ lässt sich der Reiter nicht wechseln | Trag zuerst im Reiter „Allgemein“ einen Namen ein. |
| „Diese IServ-Adresse zeigt in ein internes Netz. …“ | Euer IServ ist nur intern erreichbar. Ein Superadmin muss ihn freigeben (siehe unten). |
| „Die IServ-Adresse darf keinen eigenen Port nennen.“ | Trag die Adresse ohne Port ein, also ohne `:8443` oder Ähnliches am Ende. |
| Nach der Anmeldung im IServ kommt eine Fehlermeldung zur Weiterleitung | Die Weiterleitungs-URI im IServ stimmt nicht genau. Kopiere sie noch einmal aus HTMLShare. |
| Die Anmeldung bricht ab mit „weil die Anbindung nicht vollständig eingerichtet ist (Scopes)“ | Der IServ gibt dem Client einen angeforderten Scope nicht. Meist ist es der Scope für die Gruppen: Stell die Auswahl bei „Scopes“ auf `iserv:auth:groups:v1` um (oder zurück auf `iserv:groups`) und prüf im IServ, dass alle angezeigten Scopes freigegeben sind. |
| Der IServ nimmt die Anmeldung an, HTMLShare lehnt sie aber ab | Die Rolle oder Gruppe der Person passt nicht zu den „Zugelassenen IServ-Rollen und -Gruppen“, oder im IServ fehlen die Scopes „Gruppen“ und „Rollen“. |
| Du willst später die IServ-Adresse ändern | Der Dialog warnt dich vorher: Eine neue Adresse löst bei allen Konten der Gruppe die IServ-Verknüpfung. Sie entsteht beim nächsten Anmelden neu. |

Weitere Hinweise stehen unter [Gruppen](gruppen.md), Abschnitt „Anmeldung über IServ je Gruppe“.

## Für Superadmins

- **Einrichtung freigeben:** Admin → **Gruppen** → in der Zeile der Gruppe auf **IServ** → Haken **Admin der Gruppe darf den IServ selbst einrichten und einschalten** → **Speichern**. Du bekommst danach bei jeder Änderung der Verbindung eine Mail. Die Hintergründe stehen unter [Gruppen](gruppen.md).
- **IServ im internen Netz:** HTMLShare ruft IServ-Adressen nur ab, wenn sie aus dem Internet erreichbar sind. Für einen IServ, der nur intern erreichbar ist, trägst du den Hostnamen unter Admin → **Einstellungen**, Reiter **Anmeldung und Konten**, Karte „Anmeldung über IServ“, in die Ausnahmeliste ein ([Konfiguration](konfiguration.md)).
- **Selbst einrichten:** Die Schritte oben gelten genauso, wenn du den IServ für eine Gruppe einträgst. Du öffnest dafür Admin → **Gruppen** statt „Meine Gruppe“.
