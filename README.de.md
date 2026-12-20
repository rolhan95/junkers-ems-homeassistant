# Junkers EMS für Home Assistant

[English](README.md)

Junkers EMS bindet eine Junkers-Gastherme über ein
[EMS-ESP](https://emsesp.org)-Gateway in Home Assistant ein. Die Integration
liest Therme und Heizungsregler über die REST-API des Gateways und ergänzt
Kennzahlen, die zeigen, wie sich der Brenner verhält, zum Beispiel wenn die
Therme neben einer Wärmepumpe nur die Spitzenlast abdeckt.

Die Integration wird vollständig in der Oberfläche von Home Assistant
eingerichtet. Sie braucht kein YAML und kein MQTT.

## Funktionen

- **Liest nur.** Diese Version schreibt nichts an das Gateway. Sie sendet
  ausschließlich GET-Anfragen und kann an der Heizung nichts verändern.
- **Drei Geräte** in Home Assistant: EMS-ESP-Gateway, Gastherme und
  Heizungsregler.
- **Werte der Therme:** Vorlauf- und Rücklauftemperatur, Vorlauf-Soll,
  Vorlauf-Obergrenze, Brennerleistung, Brennerstarts, Brennerlaufzeit,
  Anlagendruck, Warmwassertemperatur und Warmwasser-Soll, Stör- und
  Servicecodes sowie die Zustände von Heizbetrieb, Warmwasserbereitung,
  Brenner, Pumpe und Gas-Sperre.
- **Werte des Reglers:** Betriebsart, aktuelle Stufe, Raum-Soll und
  Raumtemperatur, Vorlauf-Soll des Heizkreises, minimale und maximale
  Vorlauftemperatur, Auslegungstemperatur, Sommerumschaltung und Störcode.
- **Werte des Gateways:** Firmware-Version, Bus-Protokoll, Empfangs- und
  Sendequalität, Verbindung zum EMS-Bus sowie die Anzeige, ob der
  Nur-Lesen-Modus von EMS-ESP aktiv oder das Senden pausiert ist.
- **Taktverhalten des Brenners:** Brennerstarts in der letzten Stunde,
  Brennerstarts heute und mittlere Brennerlaufzeit je Start.
- **Gasverbrauch und Gasanteil** (optional): Mit einem Gaszähler zeigt die
  Integration den Gasverbrauch des Tages. Mit dem Wärmemengenzähler einer
  Wärmepumpe zeigt sie zusätzlich, welcher Anteil der Wärme des Tages aus Gas
  stammt.
- **Nur was die Anlage meldet.** Entitäten entstehen für die Werte, die das
  Gateway tatsächlich liefert. Werte, die später hinzukommen, werden von
  selbst ergänzt. Seltener gebrauchte Werte sind vorhanden, aber zunächst
  deaktiviert.
- **Robust:** Ist das Gateway nicht erreichbar, werden die Entitäten als nicht
  verfügbar angezeigt, und die Integration versucht es mit wachsenden Pausen
  von bis zu fünf Minuten erneut. Nach einem Neustart zeigt sie den Zustand,
  den sie vom Gateway liest.
- **Diagnose:** Der Download enthält die Rohantworten des Gateways. Adressen
  und das Zugriffstoken werden entfernt.
- Oberfläche auf Deutsch und Englisch.

## Voraussetzungen

- Home Assistant 2026.10 oder neuer
- Ein EMS-ESP-Gateway, das Home Assistant im Netzwerk erreicht
- Eine Therme am EMS-Bus, die EMS-ESP erkennt. Ein Heizungsregler ist
  optional.

## Installation

1. HACS in Home Assistant öffnen.
2. `https://github.com/rolhan95/junkers-ems-homeassistant` als
   benutzerdefiniertes Repository vom Typ „Integration“ hinzufügen.
3. „Junkers EMS“ installieren und Home Assistant neu starten.

## Einrichtung

Unter **Einstellungen > Geräte & Dienste > Integration hinzufügen** den
Eintrag **Junkers EMS** wählen. Ein Gateway, das sich im Netzwerk mit einem
Rechnernamen meldet, der mit `ems-esp` beginnt, wird von selbst angeboten.

| Feld | Bedeutung |
| --- | --- |
| Adresse des Gateways | Rechnername oder IP-Adresse, zum Beispiel `ems-esp.local` |
| Zugriffstoken | Optional. Bis EMS-ESP 3.9 ist zum Lesen kein Token nötig. Ab EMS-ESP 3.10 verlangt das Gateway auch zum Lesen einen API-Schlüssel. |
| Abfrageintervall | Wie oft die Werte gelesen werden, in Sekunden (Standard 30) |
| Schreibzugriff erlauben | Wird für die schreibenden Funktionen einer späteren Version gespeichert. Diese Version liest nur. |

Die Verbindung wird geprüft, bevor der Eintrag gespeichert wird. Adresse,
Token und Schreibzugriff lassen sich später über **Neu konfigurieren** ändern.

### Zähler

Unter **Konfigurieren** lassen sich das Abfrageintervall ändern und Zähler
auswählen:

| Feld | Bedeutung |
| --- | --- |
| Gaszähler | Sensor mit dem fortlaufenden Zählerstand des Gaszählers |
| Einheit des Gaszählers | Kubikmeter oder Kilowattstunden |
| Brennwert | Energie je Kubikmeter Gas, nur bei einem Zähler in Kubikmetern nötig |
| Wärmemenge der Wärmepumpe | Sensor mit der fortlaufend gezählten Wärme der Wärmepumpe |

Der Gasanteil wird je Tag berechnet:

```
Gasanteil = Gas-Energie / (Gas-Energie + Wärme der Wärmepumpe)
```

Die Zähler werden auch gelesen, solange das Gateway nicht erreichbar ist. Ein
einzelner Zählerstand unter dem vorherigen wird ignoriert. Erst nach drei
solchen Zählerständen in Folge geht die Integration von einem neuen oder
zurückgesetzten Zähler aus und zählt von dort weiter.

## So entstehen die Brenner-Kennzahlen

Die Integration merkt sich den Zähler der Brennerstarts und die
Brennerlaufzeit der Therme, sobald sie sich ändern. Daraus berechnet sie:

- **Brennerstarts letzte Stunde:** Differenz des Startzählers über die letzten
  60 Minuten
- **Brennerstarts heute:** Differenz seit Mitternacht
- **Mittlere Brennerlaufzeit je Start:** Brennerminuten geteilt durch
  Brennerstarts über die letzten 24 Stunden

Der Verlauf bleibt über Neustarts von Home Assistant erhalten. Konnte die
Therme länger als 15 Minuten nicht gelesen werden und gab es in dieser Zeit
Brennerstarts, werden die Kennzahlen, deren Zeitraum in dieser Lücke beginnt,
als unbekannt angezeigt, weil der Zeitpunkt dieser Starts nicht bekannt ist.

## Hinweise

Dieses Projekt steht in keiner Verbindung zu Junkers, Bosch oder dem
EMS-ESP-Projekt. Alle Produktnamen gehören ihren Inhabern.

## Lizenz

[MIT](LICENSE)
