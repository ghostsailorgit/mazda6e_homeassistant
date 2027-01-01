🇬🇧 **English version:** [README.md](README.md)

<p align="center"><img src="https://raw.githubusercontent.com/ghostsailorgit/mazda6e_homeassistant/main/custom_components/mazda6e/brand/icon@2x.png" alt="Mazda 6e für Home Assistant" width="200"></p>

# Mazda 6e für Home Assistant

Custom Integration, die die Daten eines **Mazda 6e** (und CX-6e) aus der Cloud der
offiziellen App **„MAZDA 6e & CX-6e“** abruft und in Home Assistant anzeigt.

> Inoffiziell, nicht von Mazda unterstützt. Die API ist nicht dokumentiert und kann
> sich jederzeit ändern.

## Kompatibilität

| | |
| --- | --- |
| Getestet | Mazda 6e, Region Europa, Home Assistant 2026.9 |
| Sollte funktionieren, noch ungetestet | Mazda CX-6e (gleiche App und Cloud) |
| Experimentell | Region Asien/Pazifik: Das Backend hat dort keinen REST-Endpunkt für den Zustand, daher wird er wie in der App über den MQTT-Kanal des Autos gelesen – mit einem echten Auto noch nicht bestätigt. Schlägt das fehl, wird das Auto trotzdem eingerichtet und Fernbefehle sollten funktionieren; Zustandswerte bleiben dann unbekannt. Optionale Funktionen, deren Endpunkt das regionale Backend nicht anbietet (HTTP 404, z. B. der Plan für die Batterievorheizung), werden mit einer einmaligen Warnung im Log weggelassen und automatisch ergänzt, sobald das Backend sie anbietet ([#34](https://github.com/ghostsailorgit/mazda6e_homeassistant/issues/34)) |
| Voraussetzungen | Home Assistant 2025.4 oder neuer, ein Konto für die App „MAZDA 6e & CX-6e“ |

Wenn du einen CX-6e fährst oder die Region Asien/Pazifik nutzt, eröffne bitte ein
[Issue](https://github.com/ghostsailorgit/mazda6e_homeassistant/issues/new/choose)
mit dem Diagnose-Download – auch wenn alles funktioniert, damit diese Tabelle
aktualisiert werden kann.

## Installation

### HACS (benutzerdefiniertes Repository)

1. HACS → Integrationen → ⋮ → *Benutzerdefinierte Repositories* →
   `https://github.com/ghostsailorgit/mazda6e_homeassistant`, Kategorie *Integration*.
2. „Mazda 6e“ installieren, Home Assistant neu starten.

Sobald die Integration in die HACS-Standardliste aufgenommen ist, entfällt
Schritt 1: einfach in HACS nach „Mazda 6e“ suchen.

### Manuell

Ordner `custom_components/mazda6e` nach `<config>/custom_components/` kopieren und
Home Assistant neu starten.

## Einrichtung

*Einstellungen → Geräte & Dienste → Integration hinzufügen → Mazda 6e*

1. E-Mail, Passwort und Region eingeben (dieselben Daten wie in der App).
2. Mazda schickt einen **Bestätigungscode per E-Mail** – diesen eingeben.

Gespeichert werden nur die Tokens und der Steuerschlüssel. Mit **Passwort speichern** landet auch das
Passwort im Config-Entry: Mazdas Server verwirft manchmal das Refresh-Token (beobachtet nach einem HTTP 500
beim Erneuern, nachts); die Integration meldet sich dann selbst neu an, statt nach einer Stunde nach einem
Login zu fragen. Die Neuanmeldung nutzt dieselbe Geräte-ID, Mazda verlangt also keinen neuen E-Mail-Code.
Tut es das doch oder wird das Passwort abgelehnt (z. B. in der App geändert), fragt Home Assistant sofort
nach einem Login und probiert das Passwort nicht noch einmal. Ein- und ausschalten lässt sich das später im
⋮-Menü des Eintrags unter *Neu konfigurieren*. Unter *Konfigurieren* lässt sich das Abfrageintervall (Standard: 5 Minuten)
einstellen.

> Mazda erlaubt pro Konto nur eine aktive Anmeldung: Meldet sich Home Assistant an,
> wird die App auf dem Handy abgemeldet (und umgekehrt). Abhilfe schafft ein
> **Zweitkonto nur für Home Assistant**:
>
> 1. In der App ein neues Konto mit einer anderen E-Mail-Adresse anlegen.
> 2. Mit dem Hauptkonto das Fahrzeug öffnen, auf *Teilen* tippen und das neue
>    Konto einladen.
> 3. Mit dem neuen Konto in der App anmelden und die Fahrzeugfreigabe annehmen.
> 4. Im neuen Konto eine eigene Steuer-PIN anlegen (z. B. beim Versuch, ein
>    Fenster zu öffnen – die App fragt dann danach). Die PIN gehört zum Konto,
>    das Hauptkonto-PIN gilt nicht für das Zweitkonto.
> 5. In der App wieder zum Hauptkonto wechseln. Ab jetzt nutzt nur noch Home
>    Assistant das Zweitkonto.

## Was angezeigt wird

| Bereich | Entitäten |
| --- | --- |
| Akku | Akkustand (%), Reichweite, Ladelimit |
| Laden | Ladestrom (Summe Phasen), AC-Ladestrom/Akkustrom (standardmäßig deaktiviert), Ladestatus, Restladezeit, Ladekabel eingesteckt, DC-Ladestecker eingesteckt, Lädt |
| Offen/Zu | Verriegelung, Türen (gesamt + einzeln), Kofferraum, Motorhaube, Fenster (gesamt + einzeln), Fensteröffnung je Fenster in % (standardmäßig deaktiviert) |
| Sonstiges | Kilometerstand, Innentemperatur, Klimaanlage an, Fahrzeugzustand (fährt/geparkt), Zündung (Aus/Zubehör/An, Diagnose), Reifendruck, Online-Status, Zeitpunkt der letzten Meldung |

*Fahrzeugstatus* und *Zündung* können bei geparktem Auto während einer aktiven Fern-Vorklimatisierung `driving` / an zeigen (Hochvoltsystem ist wach) und springen danach auf `parked` / aus zurück.

*Ladekabel* ist bei AC-Kabel und DC-Schnelllader gleichermaßen an; *DC-Ladestecker* nur am
DC-Lader – so lässt sich die Wallbox zu Hause von einem öffentlichen Schnelllader unterscheiden.

> Standort wird nicht angezeigt: Das Auto meldet in der Cloud-API keine Koordinaten
> (auch die offizielle App zeigt keinen Standort an), daher gibt es keine
> Standort-Entität.

Hinweis zur Verriegelung: Die Entität hat die Geräteklasse *Schloss*, d. h. **„Ein“ =
entriegelt**, „Aus“ = verriegelt.

## Fernverriegelung

Die Entität **`lock.<auto>_turen`** („Türen“) verriegelt und entriegelt das Auto aus der
Ferne – wie der Schloss-Knopf in der App. Dafür wird die **6-stellige Steuer-PIN** aus
der Mazda-App benötigt. Zwei Varianten:

- **PIN nicht speichern (Standard):** Home Assistant fragt bei jedem Ver-/Entriegeln
  nach der PIN.
- **PIN speichern:** *Integration → Konfigurieren → „Steuer-PIN speichern“* und PIN
  eingeben. Sie wird beim Speichern direkt bei Mazda geprüft. Danach funktionieren
  auch Automationen (z. B. „Um 22 Uhr verriegeln, wenn offen“). Achtung: Wer
  Zugriff auf Home Assistant hat, kann das Auto dann entriegeln.

Ablauf im Hintergrund (wie die App): Anzahl verbleibender PIN-Versuche abfragen →
PIN gegen ein `rcToken` tauschen → verschlüsselte Einmal-Seriennummer holen und mit
dem beim Login registrierten Schlüssel entschlüsseln → Befehl mit RSA-SHA256 signieren
und an `control/doors` senden → `control/control-result` abfragen, bis das Auto
bestätigt (max. 90 s).

Sicherheitsnetz: Sind keine PIN-Versuche mehr übrig, wird die PIN gar nicht erst
gesendet. Bei falscher PIN zeigt die Fehlermeldung die verbleibenden Versuche.

Nach einem bestätigten Befehl zeigt die Entität den neuen Zustand sofort an, bis das
Auto selbst einen neueren Status meldet (spätestens nach 10 Minuten).

> Das Auto braucht Mobilfunkempfang. In Tiefgaragen kann ein Befehl mit
> „nicht rechtzeitig bestätigt“ fehlschlagen.

## Klimasteuerung

Die Entität **„Klimatisierung“** (`climate.<auto>_klimatisierung`) startet und stoppt die
Standklimatisierung wie der Lüfter-Knopf in der App – z. B. um das Auto im Winter
vorzuheizen oder im Sommer vorzukühlen.

- Modi: *Aus* und *Heizen/Kühlen*, Zieltemperatur 16–30 °C in 0,5er-Schritten
- Die Klimatisierung läuft jeweils **15 Minuten** (wie der Standard in der App)
- Keine PIN nötig (die App fragt dafür auch keine ab)
- Temperatur ändern, während die Klimatisierung aus ist, merkt sich nur den Wert und
  startet nichts – erst „Einschalten“ startet mit dieser Temperatur
- Aktuelle Temperatur = Innenraumtemperatur, die das Auto meldet

Beispiel-Automation: werktags um 7:15 Uhr auf 21 °C vorheizen

```yaml
automation:
  - alias: Mazda vorheizen
    triggers:
      - trigger: time
        at: "07:15:00"
    conditions:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
    actions:
      - action: climate.set_temperature
        target:
          entity_id: climate.mazda_6e_klimatisierung
        data:
          temperature: 21
          hvac_mode: heat_cool
```

## Weitere Fernsteuerung

Alle Befehle werden wie beim Verriegeln signiert. Entitäten für Ausstattung, die das Auto
laut seiner Funktionsliste (`function-config`) nicht hat, werden nicht angelegt. Ausnahme:
Manche Autos melden dort gar keinen Sitz-Code, liefern Sitzheizung und -belüftung aber im
Status und nehmen die Befehle an (gesehen bei einem europäischen Mazda 6e) – sie bekommen
beides für jeden Sitz, den der Status meldet. Der Diagnose-Download listet die Codes des
Autos (`functions`).

| Entität | Was sie tut | PIN |
| --- | --- | --- |
| Knopf **Status vom Auto anfordern** | weckt das Auto, damit es sofort frische Daten meldet (nach ~30 s wird neu abgefragt) | – |
| Knopf **Lichthupe** / **Hupen und Blinken** | Auto auf dem Parkplatz finden | – |
| Regler **Ladelimit einstellen** | 60–100 % | – |
| Auswahl **Sitzheizung / Sitzlüftung Fahrer & Beifahrer** | Aus, Stufe 1–3 | – |
| Schalter **Lenkradheizung**, **Frontscheibe enteisen** | an/aus | – |
| Abdeckung **Fenster lüften**, **Heckklappe** | öffnen/schließen | gespeicherte PIN nötig |
| Schalter + Uhrzeit **Akku vorheizen (Plan im Auto)** | der Vorheizplan, den auch die App zeigt | – |
| Schalter + Start/Ende **Ladezeitplan (Plan im Auto)** | der Ladeplan aus der App (nur wenn einer existiert) | – |
| Schalter **Laden zur Endzeit beenden** | die Einstellung „Ende zur Uhrzeit“ des Ladeplans: an beendet das Laden zur Endzeit, aus lädt bis voll (Ladelimit). Das Auto schaltet sie aus, wenn der Ladeplan aus- und wieder eingeschaltet wird | – |

Fenster und Heckklappe fragen in Home Assistant keine PIN ab (Abdeckungen können das
nicht) – sie funktionieren nur mit gespeicherter Steuer-PIN, sonst kommt eine
Fehlermeldung.

> **Fenster öffnen nur einen Spalt.** Über Mazdas Cloud bietet das Auto nur die
> Lüftungsstellung: Die vorderen Fenster gehen etwa 10 % auf. Alle Fenster ganz
> öffnen und den Heckspoiler aus- und einfahren geht nur per Bluetooth (digitaler
> Schlüssel der App, Funktionscodes `#windowOpenBT` / `#SpoilerRaiseLowerBT`) – auch
> die App öffnet ohne Bluetooth-Verbindung zum Auto nur einen Spalt und blendet den
> Spoiler-Knopf aus. Home Assistant kann das nicht.

> **Über die Cloud nicht steuerbar.** Das Auto führt in seiner Funktionsliste
> (`function-config`) teils Umluft, Luftreiniger, Scheibenwischerheizung,
> automatische Heckklappe oder Heckspoiler auf (z. B. `ACAirCirculatorSW`,
> `ACAirPurifierSW`, `TrunkAutoSW`), Mazdas Cloud-API hat dafür aber keinen
> Endpunkt – geprüft an der kompletten Fahrzeugsteuerungs-Schnittstelle der App
> (siehe [Sunek0/ha-mazda-6e-cx6#1](https://github.com/Sunek0/ha-mazda-6e-cx6/issues/1)).
> Sie lassen sich nur im Auto oder per Bluetooth-Schlüssel der App bedienen, die
> Integration bietet dafür keine Entitäten an.

> **Gut zu wissen: das Ladelimit.** Die Mazda-App hat kein Ladelimit; die
> Integration nutzt den Endpunkt `charge/percentage` (`chargePercentageMax`). Der
> Bereich 60–100 % des Reglers ist der echte: An einem Auto getestet (Oktober
> 2026) lehnt das Auto 55 und 59 mit `COMMON_1_1_01_005 Operation Failed` ab, nimmt
> 61 an und meldet es als `maxSocPercent` zurück (1-%-Schritte). Auch die
> Bedienungsanleitung (S. 3-21) nennt 60–100 %.

Zusätzliche Sensoren: Luftfeuchte und Feinstaub im Innenraum, Lichter
(Abblend-/Fernlicht, Standlicht, Blinker – standardmäßig deaktiviert).

## Vorklimatisierung mit Abfahrtsplänen

Die Integration kann das Auto vor der Abfahrt vorheizen oder vorkühlen – mit **beliebig
vielen Abfahrtsplänen** und/oder ausgelöst durch **beliebige Home-Assistant-Trigger**.
Die Pläne liegen in Home Assistant (nicht im Auto) und funktionieren auch, wenn die
Cloud kurz nicht erreichbar ist.

**Abfahrtspläne:** *Einstellungen → Geräte & Dienste → Mazda 6e → Abfahrtsplan
hinzufügen*. Jeder Plan hat einen Namen, eine Abfahrtszeit, die Wochentage und eine
eigene Temperatur – z. B. „Arbeit, 07:30, Mo–Fr, 21 °C" und „Training, 17:00, Di+Do,
19 °C". Mehrere Pläne am selben Tag sind möglich. Jeder Plan ist ein eigenes Gerät
unterhalb des Autos (z. B. *Mazda 6e Arbeit*) mit Entitäten fürs Dashboard:
*Abfahrtsplan* (an/aus), *Abfahrtszeit*, *Temperatur*, *Frostschutz* und
*Frostschutz-Schwelle*; die Wochentage ändert man über *Neu konfigurieren* am Plan. Der
Hauptschalter *Vorklimatisierung Abfahrtspläne* schaltet alle Pläne ein oder aus.

**Frostschutz** (pro Plan, standardmäßig aus): Liegt die Vorhersage für die Abfahrt bei
oder unter der *Frostschutz-Schwelle* (Standard 3 °C, −20 bis 15 °C), enteist der Plan
zusätzlich die Frontscheibe und schaltet die Lenkradheizung ein – zusätzlich zum Profil.
Dafür braucht es eine *Wetterquelle* (siehe unten); genutzt wird die Stundenvorhersage,
liegt die Abfahrt jenseits davon der Tiefstwert des Tages. Lässt sich gar keine
Vorhersage lesen, läuft der Frostschutz trotzdem (lieber einmal zu oft enteist als
Eis kratzen). Ohne Wetterquelle läuft er nie. Beispiel: „Arbeit" mit Frostschutz bei
3 °C – bei +8 °C nur Klimatisierung, bei +1 °C Klimatisierung, Enteisen und Lenkradheizung.

**Profil** (für alle Pläne gemeinsam, unter *Konfiguration* am Gerät):

- *Vorklimatisierung Temperatur* (16–30 °C) – für den Start per Knopf oder Service;
  Pläne nutzen ihre eigene Temperatur
- *Vorklimatisierung Vorlaufzeit* (5–30 min) – so lange vor der Abfahrt wird gestartet,
  die Klimatisierung läuft genau so lange
- *Vorklimatisierung: Sitzheizung* (Fahrersitz, Aus/1–3)
- *Vorklimatisierung: Sitzheizung Beifahrer* (Aus/1–3)
- *Vorklimatisierung: Lenkradheizung*, *…: Enteisen*
- *Vorklimatisierung: Akku vorheizen* – setzt den Akku-Vorheizplan des Autos immer auf die
  nächste geplante Abfahrt (der Akku braucht mehr Vorlauf, das regelt das Auto selbst)
- *Vorklimatisierung: Wetterquelle* – wähle eine `weather.*`-Entität, um nur bei Bedarf
  vorzuklimatisieren; *Aus* (Standard) klimatisiert immer vor
- *Vorklimatisierung: Mindesttemperatur* – ist eine Wetterquelle gewählt, läuft ein
  Plan nur, wenn die stündliche Vorhersage für die Abfahrtszeit unter diesem Wert
  liegt. Schlägt die Wetterabfrage fehl (Integrationsaussetzer, keine Vorhersagedaten),
  wird trotzdem vorklimatisiert – ein Fehler blockiert nie das Vorheizen

**Anzeige:** *Nächste Abfahrt* und *Nächster Vorklimatisierungsstart* (Zeitstempel; die
Attribute zeigen den Plan, den letzten Lauf und fehlgeschlagene Schritte) sowie
*Temperatur bei Abfahrt* – die stündliche Vorhersage der Wetterquelle für die nächste
Abfahrt, alle 30 Minuten und bei jeder Änderung der Wetter-Entität aktualisiert. Liegt die Abfahrt jenseits der
Stundenvorhersage (meist ~2 Tage), zeigt er den vorhergesagten Tiefstwert des Tages
(Attribut `forecast_type`: `hourly` / `daily`); unbekannt ohne Wetterquelle oder
Vorhersage. Die Wetterbedingung fürs Vorheizen nutzt immer die Stundenvorhersage.

> **Update von 0.7 oder älter:** Die Schalter und Uhrzeiten pro Wochentag werden durch
> Abfahrtspläne ersetzt. Deine Einstellungen werden automatisch umgewandelt (Tage mit
> gleicher Uhrzeit werden ein Plan, z. B. „07:30, Di–Fr"); Dashboards und Automationen,
> die die alten Entitäten *Vorklimatisierung Montag…* / *Abfahrt Montag…* nutzen, müssen
> angepasst werden. Benötigt Home Assistant 2025.4 oder neuer.

**Knöpfe:** *Vorklimatisierung starten* / *stoppen* (sofort, mit dem Profil) und
*Nächste Abfahrt überspringen* (z. B. Feiertag, Homeoffice). Rückgängig machen per
*Überspringen aufheben* (nur verfügbar, solange eine Abfahrt übersprungen ist) oder
indem du den Plan der übersprungenen Abfahrt – oder alle Abfahrtspläne – aus- und
wieder einschaltest.

### Externe Trigger (Automationen)

| Service | Zweck |
| --- | --- |
| `mazda6e.start_preconditioning` | jetzt vorklimatisieren; optional `temperature`, `duration`, `seat_heat` (Fahrer, 0–3), `seat_heat_passenger` (0–3), `steering_wheel`, `defrost`, `battery` – leere Felder nehmen das Profil |
| `mazda6e.stop_preconditioning` | Klima, Sitz-/Lenkradheizung und Enteisen aus |
| `mazda6e.skip_next_departure` | nächste Abfahrt der Abfahrtspläne auslassen |
| `mazda6e.send_raw_command` | Diagnose, nur für Admins: sendet einen beliebigen signierten Fernbefehl (`control`, z. B. `windows`, und `params`) und liefert die Antwort des Autos – um Parameter der App herauszufinden. Das Auto führt ihn wirklich aus |
| `mazda6e.add_battery_preheat_plan` | Diagnose, nur für Admins: legt im Auto den Plan zum Vorheizen des Akkus für `departure` an (mindestens 20 Minuten voraus; `plan_type` 0) über `heating-plans/add-plan` und liefert die Antwort des Servers und die Plan-Liste. Geht auch bei Autos, deren Plan-Liste sich nicht lesen lässt. Das Auto kennt nur einen Plan: ein neuer ersetzt den alten, nach der Abfahrt schaltet er sich selbst aus |

`device_id` ist nur bei mehreren Autos nötig. `start_preconditioning` liefert als Antwort
die fehlgeschlagenen Schritte (`failed`). Jeder Lauf löst das Event
`mazda6e_preconditioning` aus (`action`: `started`/`stopped`/`skipped`, `source`:
`schedule`/`service`/`button`, `departure`, `plan`, `frost_protection`, `failed`).

Beispiel: nach dem Kalender vorheizen, nur wenn es kalt ist

```yaml
automation:
  - alias: Mazda vorheizen vor Terminen
    triggers:
      - trigger: calendar
        event: start
        entity_id: calendar.arbeit
        offset: "-0:20:00"
    conditions:
      - condition: numeric_state
        entity_id: sensor.aussentemperatur
        below: 5
    actions:
      - action: mazda6e.start_preconditioning
        data:
          temperature: 22
          duration: 20
          seat_heat: 2
          seat_heat_passenger: 1
          steering_wheel: true
          defrost: true
```

Beispiel: Abfahrtspläne an Feiertagen aussetzen

```yaml
automation:
  - alias: Mazda Abfahrt an Feiertagen überspringen
    triggers:
      - trigger: time
        at: "20:00:00"
    conditions:
      - condition: state
        entity_id: binary_sensor.feiertag_morgen
        state: "on"
    actions:
      - action: mazda6e.skip_next_departure
```

Beispiel: Benachrichtigung, wenn ein Schritt fehlschlägt

```yaml
automation:
  - alias: Mazda Vorklimatisierung fehlgeschlagen
    triggers:
      - trigger: event
        event_type: mazda6e_preconditioning
    conditions:
      - "{{ trigger.event.data.failed | length > 0 }}"
    actions:
      - action: notify.mobile_app_handy
        data:
          message: "Vorklimatisierung: fehlgeschlagen {{ trigger.event.data.failed | join(', ') }}"
```

## Account ohne Home Assistant testen

```bash
pip install aiohttp cryptography
python scripts/mazda6e_cli.py --email du@example.com login
python scripts/mazda6e_cli.py --email du@example.com status --raw
```

`login` fragt nach Passwort und ggf. E-Mail-Code und speichert die Sitzung in
`~/.mazda6e_cli.json`; alle anderen Befehle laufen danach ohne Passwort. Die Anmeldung
meldet App bzw. Home Assistant ab, wenn sie dasselbe Konto nutzen.

| Befehl | Funktion |
| --- | --- |
| `status [--raw]` | ausgewerteter (und roher) Fahrzeugstatus |
| `probe [--out VERZ]` | fragt alle bekannten Lese-Endpoints ab, speichert die Rohantworten und zeigt Felder, die die Integration noch nicht nutzt – bitte anhängen, wenn sich ein Auto anders verhält |
| `call PFAD [JSON]` | roher authentifizierter Aufruf, zum Erkunden der API |
| `lock` / `unlock` | Fernverriegelung (fragt nach der Steuer-PIN oder nutzt die mit `login --save-pin` bzw. `save-pin` gespeicherte) |
| `windows` | fordert einen frischen Status vom Auto an und zeigt Offen-Zustand und Öffnungsgrad je Fenster |
| `raw CONTROL [JSON] [--no-pin]` | signierter Fernbefehl, z. B. `raw windows '{"command": "window", "open": false}'` – um Parameter herauszufinden; das Auto führt ihn wirklich aus |
| `climate on 21` / `climate off` | Klimatisierung |
| `charge-plan add 2300 0600` | legt einen Ladezeitplan an; `modify ID HHMM HHMM`, `enable ID`, `disable ID`, `delete ID` ändern ihn; `--until-full` (add/modify) lädt bis voll statt zur Endzeit zu stoppen, `modify … --end-at-time` schaltet zurück |

## Fehlersuche

- Debug-Log aktivieren:
  ```yaml
  logger:
    logs:
      custom_components.mazda6e: debug
  ```
- *Diagnose herunterladen* auf der Integrationsseite liefert die Rohdaten des
  Fahrzeugs (VIN und Tokens werden geschwärzt). Damit lassen sich unbekannte
  Felder zuordnen.
- Entitäten nicht verfügbar und *Token refresh failed* im Log: Mazdas Server lehnt
  die Erneuerung der Anmeldung manchmal eine Zeit lang ab. Die Integration versucht es
  eine Stunde lang weiter und fragt erst dann nach einem neuen Login. Die Logzeile
  zeigt Code und Meldung des Servers. Musst du dich oft neu anmelden, schalte
  **Passwort speichern** ein (⋮-Menü des Eintrags → *Neu konfigurieren*): Dann meldet
  sich die Integration selbst neu an.
- Kommst du nicht weiter? [Eröffne ein Issue](https://github.com/ghostsailorgit/mazda6e_homeassistant/issues/new/choose)
  mit der Diagnose-Datei – poste nie Passwort, PIN oder Tokens.

## Hintergrund (Recherche)

Der Mazda 6e basiert auf einer Plattform von Changan (Deepal SL03). Die App spricht
deshalb **nicht** mit dem alten MyMazda-Backend (das von `pymazda` genutzt wurde),
sondern mit Changans „CMA“-Gateway:

| Region | Basis-URL |
| --- | --- |
| Europa | `https://cma-m.iov.changanauto.com.de/cma-app-gw` |
| Asien/Pazifik | `https://cma.iov.changanauto.sg/cma-app-gw` |

Ablauf wie in der App:

1. `cma-app-auth/api/login/email-pass-in/v2` – E-Mail und Passwort werden mit einem
   in der App eingebetteten RSA-Schlüssel verschlüsselt; zusätzlich wird ein
   eigener öffentlicher Schlüssel (`pubKey`) registriert.
2. Bei einem neuen Gerät (`emailVerify: true`) schickt Mazda einen Code per E-Mail
   (`send-email/device-login/send`), der mit `login-device/email-verify` bestätigt wird.
3. Fahrzeugliste: `cma-app-user/api/car/vehicles` (bzw. `vehicle/vehicles`)
4. Status: `cma-app-car-condition/api/vehicle/condition/v2`. In Asien/Pazifik gibt es
   diese Route nicht (HTTP 404): Dort kommen Broker-Konfiguration und Passwort von
   `https://cma-m.iov.changanauto.sg/user-apigw` (`vot-connect-conf-center/api/device/getConnConf`,
   `vot-connect-auth-center/api/auth/getAuthTokenByUserId`, Header `X-Tsp-User-Token`),
   und der Zustand wird über MQTT 5 (TLS, Port 8883) mit einer AES-verschlüsselten
   `car_condition`-Anfrage gelesen (`mqtt.py`).
5. Token-Erneuerung: `cma-app-auth/api/auth/refresh-token`

Optionale Endpunkte wie `cma-app-user/api/vehicle/function-config` und
`cma-app-car-control/api/heating-plans/query/list` fehlen auf manchen regionalen
Gateways (Asien/Pazifik antwortet mit HTTP 404). Die Integration richtet das Auto
dann ohne die zugehörigen Entitäten ein und fragt bei jeder Abfrage erneut nach.

Die Protokolldetails stammen aus den bestehenden Community-Projekten
[fano0001/home-assistant-mazda-6e](https://github.com/fano0001/home-assistant-mazda-6e) (Apache-2.0)
und [Sunek0/ha-mazda-6e-cx6](https://github.com/Sunek0/ha-mazda-6e-cx6) (MIT).
`custom_components/mazda6e/crypto.py` basiert auf fano0001s `credential_crypto.py`
(Apache-2.0, Urheberhinweis im Dateikopf), `mqtt.py` auf fano0001s `mqtt.py`
(Apache-2.0, aufbauend auf Sunek0s MIT-lizenzierter Arbeit, siehe `LICENSE-MIT-Sunek0.txt`).

### Protokoll-Unsicherheiten

Die beiden Referenzprojekte unterscheiden sich an einigen Stellen; umgesetzt ist jeweils:

- Hupen/Blinken: `type` 1 = nur Licht, 3 = Licht + Hupe (laut Sunek0; fano nutzt 1 für
  „Auto finden“) – daher zwei Knöpfe
- Fenster: ohne `openType` (fano). Mit jedem probierten `openType` (0–11, 20, 50, 99–101, 255, -1, auch Sunek0s 10)
  lehnt ein Mazda 6e in Europa das Öffnen mit „The Controller Is Not Responding“ ab.
  Die Listen `windows`/`openDegree` im Status nennen die hinteren Fenster zuerst
- Signatur: ohne leeres `rcToken` bei Befehlen ohne PIN

Falls etwas davon am echten Auto nicht klappt, bitte mit Debug-Log melden.

## Entwicklung

```bash
# API-Client und Datenaufbereitung (ohne Home Assistant)
pip install aiohttp cryptography pytest
pytest tests --ignore tests/ha

# Home-Assistant-Teil (Config-Flow, Entitäten) – separate venv, Python 3.13
pip install -r requirements_test.txt
pytest tests/ha
```

Die beiden Suites laufen getrennt, weil das HA-Test-Plugin Netzwerk-Sockets global
sperrt, die der Fake-Server der API-Tests braucht.
