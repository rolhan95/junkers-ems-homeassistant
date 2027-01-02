# Junkers EMS für Home Assistant

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/custom_components/junkers_ems/brand/dark_logo.png">
    <img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/custom_components/junkers_ems/brand/logo.png" alt="Junkers EMS" height="64">
  </picture>
</p>

[English](README.md)

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rolhan95&repository=junkers-ems-homeassistant&category=integration)

Junkers EMS bindet eine Junkers-Gastherme über ein
[EMS-ESP](https://emsesp.org)-Gateway in Home Assistant ein. Die Integration
liest Therme und Heizungsregler über die REST-API des Gateways und ergänzt
Kennzahlen, die zeigen, wie sich der Brenner verhält. Auf Wunsch gibt sie die
Therme frei oder sperrt sie, zum Beispiel wenn die Therme neben einer
Wärmepumpe nur die Spitzenlast abdeckt.

Die Integration wird vollständig in der Oberfläche von Home Assistant
eingerichtet. Sie braucht kein YAML und kein MQTT.

## Bilder

Alle Bilder zeigen nachgebildete Geräte und Beispielwerte. Ein Klick vergrößert das Bild.

<a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/dashboard.de.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/dashboard.de.png" alt="Dashboard mit Vorlauf- und Rücklauftemperatur, Brenner, Gas-Freigabe, Regler und Gasverbrauch" width="860"></a>

| Einrichtung | Gerät | Optionen |
| :---: | :---: | :---: |
| <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/setup.de.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/setup.de.png" alt="Einrichtungsdialog mit Gateway-Adresse, Zugriffstoken, Abfrageintervall und Schreibzugriff" width="270"></a> | <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/device.de.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/device.de.png" alt="Geräteseite der Gastherme mit Einstellungen und Sensoren" width="270"></a> | <a href="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/options.de.png"><img src="https://raw.githubusercontent.com/rolhan95/junkers-ems-homeassistant/main/docs/images/options.de.png" alt="Optionen mit Gaszähler, Brennwert, Wärme der Wärmepumpe und Mindestlaufzeit" width="270"></a> |

## Funktionen

- **Liest nur, solange Sie nichts anderes erlauben.** Ohne Schreibzugriff
  sendet die Integration ausschließlich Leseanfragen, hat keine schaltenden
  Entitäten und kann an der Heizung nichts verändern.
- **Gas-Freigabe** (mit Schreibzugriff): Ein Schalter gibt die Therme für den
  Heizbetrieb frei oder sperrt sie. Eine Mindestlaufzeit nach der Freigabe und
  eine Mindestsperrzeit nach der Sperre verhindern häufiges Umschalten.
- **Legionellen-Freigabe** (mit Schreibzugriff): Eine Aktion gibt die Therme
  einmalig für eine wählbare Dauer frei, zum Beispiel für die wöchentliche
  Warmwasser-Desinfektion.
- **Vorlauf-Obergrenze** (mit Schreibzugriff): Die höchste Vorlauftemperatur
  der Therme lässt sich zwischen 30 und 75 °C einstellen.
- **Betriebsart des Reglers** (mit Schreibzugriff): Frostschutz, Sparen,
  Heizen oder Automatik.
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

- Home Assistant 2026.12 oder neuer
- Ein EMS-ESP-Gateway, das Home Assistant im Netzwerk erreicht
- Eine Therme am EMS-Bus, die EMS-ESP erkennt. Ein Heizungsregler ist
  optional.

## Installation

**Am schnellsten mit den beiden Knöpfen** (HACS muss installiert sein):

1. Repository in HACS öffnen, **Herunterladen** wählen und Home Assistant neu starten:

   [![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rolhan95&repository=junkers-ems-homeassistant&category=integration)

2. Nach dem Neustart die Einrichtung starten:

   [![Integration einrichten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=junkers_ems)

Beim ersten Mal fragt die Seite von „My Home Assistant“ nach der Adresse Ihres Home Assistant.

Von Hand geht es so:

1. HACS in Home Assistant öffnen.
2. `https://github.com/rolhan95/junkers-ems-homeassistant` als
   benutzerdefiniertes Repository vom Typ „Integration“ hinzufügen.
3. „Junkers EMS“ installieren und Home Assistant neu starten.

## Einrichtung

Unter **Einstellungen > Geräte & Dienste > Integration hinzufügen** den
Eintrag **Junkers EMS** wählen. Ein Gateway, das sich im Netzwerk mit einem
Rechnernamen meldet, der mit `ems-esp` beginnt, wird von selbst angeboten.
Name und Adresse stammen dabei vom Gerät selbst. Prüfen Sie deshalb die
angezeigte Adresse, bevor Sie fortfahren.

| Feld | Bedeutung |
| --- | --- |
| Adresse des Gateways | Rechnername oder IP-Adresse, zum Beispiel `ems-esp.local`. Mit vorangestelltem `https://` wird das Gateway verschlüsselt abgefragt, wenn es unter einer solchen Adresse erreichbar ist. |
| Zugriffstoken | Für den Schreibzugriff nötig: Token eines Admin-Benutzers aus EMS-ESP. Zum Lesen ist bis EMS-ESP 3.9 kein Token nötig. Ab EMS-ESP 3.10 verlangt das Gateway auch zum Lesen einen API-Schlüssel. Das Token wird nur mitgesendet, wenn das Gateway es verlangt. Ohne `https://` in der Adresse geht es unverschlüsselt durch Ihr Netzwerk. |
| Abfrageintervall | Wie oft die Werte gelesen werden, in Sekunden (Standard 30) |
| Schreibzugriff erlauben | Standardmäßig aus. Erst wenn Sie ihn einschalten, gibt es die Gas-Freigabe, die Vorlauf-Obergrenze und die Betriebsart als Einstellungen. |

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

## Die Therme steuern

Die folgenden Funktionen gibt es nur, wenn **Schreibzugriff erlauben**
eingeschaltet und ein Zugriffstoken eingetragen ist. Wird der Schreibzugriff
später ausgeschaltet, verschwinden sie wieder.

### Gas-Freigabe

Der Schalter **Gas-Freigabe** steuert die Einstellung, mit der EMS-ESP den
Heizbetrieb der Therme ausgeschaltet hält:

- **Ein:** Die Therme ist freigegeben und heizt, wenn der Heizungsregler
  Wärme anfordert.
- **Aus:** Die Therme ist für den Heizbetrieb gesperrt.

Damit die Therme nicht taktet, gelten zwei Zeiten, die sich unter
**Konfigurieren** einstellen lassen:

| Feld | Bedeutung |
| --- | --- |
| Mindestlaufzeit nach Freigabe | So lange bleibt die Therme nach einer Freigabe mindestens freigegeben (Standard 120 Minuten) |
| Mindestsperrzeit nach Sperre | So lange bleibt die Therme nach einer Sperre mindestens gesperrt (Standard 30 Minuten) |

Ein zu frühes Umschalten wird mit einer Meldung abgelehnt, die die Uhrzeit
nennt, ab der es möglich ist. Der Sensor **Gas-Freigabe schaltbar ab** zeigt
diese Uhrzeit ebenfalls. Die Zeiten gelten auch dann, wenn die Sperre direkt
in EMS-ESP geändert wurde, und bleiben über einen Neustart von Home Assistant
erhalten.

So geht die Integration mit der Therme um:

- Vor jedem Schreiben liest sie die aktuellen Werte. Stimmt der Zustand
  bereits, schreibt sie nichts.
- Nach jedem Schreiben liest sie den Wert zurück. Meldet das Gateway
  weiterhin den alten Wert, erscheint eine Fehlermeldung.
- Nach einem Neustart von Home Assistant übernimmt sie den Zustand, den das
  Gateway meldet. Sie setzt nichts von selbst.
- Ist das Gateway nicht erreichbar, ändert sie nichts. Die Therme regelt dann
  weiter über den Heizungsregler.
- Ist in EMS-ESP der Nur-Lesen-Modus aktiv oder das Senden pausiert, schreibt
  sie nichts und nennt den Grund.

Die Sperre liegt im Gateway. Nach einem Neustart des Gateways gilt dessen
eigene Einstellung, und die Integration zeigt den Zustand, den das Gateway
dann meldet.

Der Sensor **Gas-Sperre ohne Wirkung** meldet ein Problem, wenn die Therme
länger als fünf Minuten gesperrt ist und der Brenner trotzdem für den
Heizbetrieb läuft.

### Legionellen-Freigabe

Die Aktion **Legionellen-Freigabe starten** (`junkers_ems.legionella_boost`)
gibt die Therme einmalig für die gewählte Dauer frei. Als Ziel dient der
Schalter **Gas-Freigabe**. Die Aktion lässt sich in einer Automation
verwenden, zum Beispiel einmal pro Woche vor der Warmwasser-Desinfektion.

- Die Freigabe dauert mindestens 15 Minuten.
- Die Freigabe funktioniert auch, während die Mindestsperrzeit nach einer
  Sperre von Hand läuft. Hat eine Legionellen-Freigabe die Therme wieder
  gesperrt, gilt die Mindestsperrzeit auch für die nächste
  Legionellen-Freigabe.
- War die Therme vorher gesperrt, wird sie nach Ablauf der Dauer wieder
  gesperrt. War sie bereits freigegeben, bleibt sie freigegeben.
- Solange die Freigabe läuft, lässt sich die Therme nicht sperren. Ein
  erneuter Aufruf der Aktion ersetzt die laufende Freigabe durch die neue
  Dauer.
- Wird Home Assistant während der Freigabe neu gestartet, bleibt die Therme
  freigegeben.

### Vorlauf-Obergrenze

Die Einstellung **Vorlauf-Obergrenze** legt die höchste Vorlauftemperatur der
Therme fest, in ganzen Grad zwischen 30 und 75 °C. Geschrieben wird höchstens
alle 15 Minuten und nur, wenn sich der Wert um mindestens 1 K ändert. Den
Vorlauf-Sollwert selbst gibt weiterhin der Heizungsregler vor. Die Integration
schreibt ihn nie.

### Betriebsart

Die Auswahl **Betriebsart** am Heizungsregler stellt Frostschutz, Sparen,
Heizen oder Automatik ein.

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
