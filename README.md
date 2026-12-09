<p align="center">
  <img src="custom_components/wzkomuna/brand/icon@2x.png" alt="komuna WZKO Icon" width="128" />
</p>

# komuna Wasserzählerkarte Online (WZKO) für Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

Home-Assistant-Integration (HACS-kompatibel) für die **komuna Wasserzählerkarte ONLINE** (`https://wzko.komuna.net/Citizen/<Gemeinde-ID>`), mit der du deinen Wasserzählerstand entweder **manuell** über das Dashboard oder **direkt aus einem bestehenden Home-Assistant-Wasserzähler-Sensor** (z. B. AI-on-the-Edge, ESPHome, HomeWizard, Impulszähler) melden kannst.

## Funktionen

- **Funktioniert für alle Gemeinden mit komuna WZKO** (einfach die Portal-URL vom Anschreiben angeben, z. B. `https://wzko.komuna.net/Citizen/370` oder nur die Gemeinde-ID `370`).
- **Zwei Abgabemodi gleichzeitig unterstützt:**
  - **Bestehender HA-Sensor:** Verknüpft einen beliebigen Sensor (`m³` oder `L` — Liter werden automatisch in `m³` umgerechnet) und rundet auf ganze Kubikmeter (Standard: Vorkommastellen/Abrunden, wie bei Wasserzählern üblich; konfigurierbar auf Abrunden, Kaufmännisch runden oder Aufrunden).
  - **Manuelle Eingabe:** Über eine `number`-Entität im Dashboard oder direkt über die Aktion `wzkomuna.submit_reading`.
- **Volle Portal-Transparenz in Home Assistant:**
  - Aktuell im Portal gespeicherter Zählerstand
  - Vorjahresstand, Vorjahresverbrauch und berechneter aktueller Verbrauch
  - Vorgemerkter Zählerstand (Live-Vorschau des exakt zu übermittelnden Ganzzahl-Werts)
  - Abgabezeitraum & Binärsensor `Abgabezeitraum aktiv`
  - Zeitstempel & Bestätigung der letzten über HA ausgelösten Meldung
- **Testlauf (`dry_run: true`):** Prüft Login, Datumsbereich und Zählerstand live gegen das Portal, ohne einen Zählerstand abzusenden.
- **Jährlich wechselnde Zugangsdaten:** Über **Neu konfigurieren** (Reconfigure) oder automatische **Erneute Authentifizierung** (Reauth) lassen sich Benutzername & Passwort vom neuen Anschreiben direkt in der UI aktualisieren, ohne Entitäten oder Automationen zu verlieren.
- **Kein Browser / Playwright im Betrieb nötig:** Direkte, leichtgewichtige `aiohttp`-Kommunikation ohne zusätzliche Python-Abhängigkeiten.

## Installation über HACS

1. Öffne **HACS** in Home Assistant.
2. Klicke oben rechts auf das Menü (`⋮`) → **Benutzerdefinierte Repositories**.
3. Füge `https://github.com/tsgoff/wzkomuna-ha` als Kategorie **Integration** hinzu.
4. Suche nach **komuna Wasserzählerkarte Online (WZKO)** und installiere die Integration.
5. Starte Home Assistant neu.
6. Gehe zu **Einstellungen → Geräte & Dienste → Integration hinzufügen** und suche nach **komuna Wasserzählerkarte Online (WZKO)**.

### Manuelle Installation

Kopiere den Ordner `custom_components/wzkomuna` in das Verzeichnis `<config>/custom_components/wzkomuna` deiner Home-Assistant-Installation und starte Home Assistant neu.

## Einrichtung

Bei der Einrichtung gibst du ein:
- **Portal-URL:** z. B. `https://wzko.komuna.net/Citizen/370` (oder nur `370`)
- **Benutzername & Passwort:** Vom Anschreiben deiner Gemeinde
- **Wasserzähler-Sensor (optional):** z. B. `sensor.wasserzahler_hauptzahler`
- **Rundungsmodus:**
  - `Vorkommastellen / Abrunden (Standard)` — liest wie auf der Wasseruhr nur die vollen m³ ab (`269.87 m³` → `269 m³`)
  - `Kaufmännisch runden` (`269.5 m³` → `270 m³`)
  - `Aufrunden` (`269.1 m³` → `270 m³`)

Alle Optionen (Sensor, Rundungsmodus, Abfrageintervall) lassen sich jederzeit unter **Konfigurieren** ändern. Zugangsdaten lassen sich unter **Neu konfigurieren** aktualisieren.

## Entitäten

| Plattform | Entität | Beschreibung |
|---|---|---|
| `sensor` | Portal-Zählerstand | Aktuell im Portal hinterlegter Zählerstand (`m³`) |
| `sensor` | Vorjahresstand | Vom Portal übernommener Zählerstand des Vorjahres (`m³`) |
| `sensor` | Vorjahresverbrauch | Verbrauch des Vorjahres (`m³`) |
| `sensor` | Aktueller Verbrauch | Differenz aus Portal-Zählerstand und Vorjahresstand (`m³`) |
| `sensor` | Vorgemerkter Zählerstand | Live-Vorschau des ganzzahligen Werts (`m³`), der gemeldet würde |
| `sensor` | Abgabezeitraum | Freigabezeitraum laut Portal (z. B. `30.11.2026 - 10.01.2027`) |
| `sensor` | Letzte Meldung | Zeitstempel & Bestätigungsdetails der letzten Meldung über HA |
| `binary_sensor` | Abgabezeitraum aktiv | `on`, wenn das Online-Portal aktuell eine Abgabe erlaubt |
| `number` | Manueller Zählerstand | Eingabefeld für manuelle Meldungen (`m³`, ganzzahlig) |
| `button` | Zählerstand aus Sensor melden | Übermittelt den aktuellen Wert des verknüpften HA-Sensors *(nur sichtbar, wenn ein Sensor konfiguriert ist)* |
| `button` | Manuellen Zählerstand melden | Übermittelt den Wert aus `Manueller Zählerstand` |
| `button` | Portaldaten aktualisieren | Aktualisiert die Portaldaten sofort |

## Aktionen (Services)

### `wzkomuna.submit_reading`

Übermittelt einen Zählerstand an das Portal (mit optionalem Rückgabewert für Automationen/Benachrichtigungen).

**Beispiel 1: Testlauf mit konfiguriertem Sensor (sendet nichts ab)**

```yaml
action: wzkomuna.submit_reading
data:
  dry_run: true
```

**Beispiel 2: Konkreten Home-Assistant-Sensor melden**

```yaml
action: wzkomuna.submit_reading
data:
  entity_id: sensor.wasserzahler_hauptzahler
  rounding_mode: floor
```

**Beispiel 3: Manuellen Zählerstand mit eigenem Ablesedatum melden**

```yaml
action: wzkomuna.submit_reading
data:
  reading: 269
  reading_date: "2026-12-09"
```

### Beispiel-Automation (automatische Meldung am 31.12.)

```yaml
alias: Wasserzählerstand automatisch an Gemeinde melden
trigger:
  - platform: time
    at: "10:00:00"
condition:
  - condition: template
    value_template: "{{ now().month == 12 and now().day == 31 }}"
  - condition: state
    entity_id: binary_sensor.wasserzahler_12345678_abgabezeitraum_aktiv
    state: "on"
action:
  - action: wzkomuna.submit_reading
    response_variable: result
  - action: notify.persistent_notification
    data:
      title: Wasserzählerstand gemeldet
      message: >-
        Zähler {{ result.meter_number }}: {{ result.submitted_reading }} m³
        am {{ result.reading_date }} gemeldet ({{ result.message }}).
```

## Hinweis

Dieses Projekt ist eine inoffizielle Community-Integration und steht in keiner Verbindung zur komuna GmbH oder einzelnen Gemeinden. Bitte prüfe die übermittelten Werte (z. B. zuerst mit `dry_run: true`) und achte auf die Vorgaben deiner Gemeinde.
