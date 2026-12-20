# Security notes

Known limits of the integration that were accepted on purpose, with the
reason. Deutsche Fassung weiter unten.

## Connection to the gateway

EMS-ESP itself only offers plain HTTP. Unless the address is entered with
`https://` (which needs something in front of the gateway that offers it),
requests and answers cross the local network unencrypted. This includes the
access token whenever the gateway asks for it, which is the case for every
write and, from EMS-ESP 3.10, for reading as well.

Accepted because the gateway offers nothing else. What the integration does
about it: an `https://` address is requested encrypted with certificate check
and is never downgraded, the token is not sent with requests that do not need
it, and the setup form says so. Keep the gateway in a network you trust.

## Discovery in the network

A gateway found in the network is identified by what the device says about
itself. This cannot be verified. Another device in the same network can
announce itself under the same name.

Accepted because discovery works this way in general. What the integration
does about it: the discovered device is shown with its address and has to be
confirmed before anything can be entered, two devices with the same name are
listed side by side, and the token is only entered after the confirmation.
Check the address before you continue, or enter the address by hand.

---

# Sicherheitshinweise

Bekannte Grenzen der Integration, die bewusst akzeptiert sind, mit
Begründung.

## Verbindung zum Gateway

EMS-ESP selbst bietet nur unverschlüsseltes HTTP. Wenn die Adresse nicht mit
`https://` eingetragen ist (dafür muss dem Gateway etwas vorgeschaltet sein,
das es anbietet), gehen Anfragen und Antworten unverschlüsselt durch das
lokale Netzwerk. Das gilt auch für das Zugriffstoken, sobald das Gateway es
verlangt: bei jedem Schreiben und ab EMS-ESP 3.10 auch beim Lesen.

Akzeptiert, weil das Gateway nichts anderes anbietet. Das tut die Integration
dagegen: Eine Adresse mit `https://` wird verschlüsselt und mit
Zertifikatsprüfung abgefragt und nie zurückgestuft, das Token wird bei
Anfragen, die es nicht brauchen, nicht mitgesendet, und das Formular der
Einrichtung weist darauf hin. Betreiben Sie das Gateway in einem Netzwerk,
dem Sie vertrauen.

## Erkennung im Netzwerk

Ein im Netzwerk gefundenes Gateway wird an dem erkannt, was das Gerät über
sich selbst angibt. Das lässt sich nicht prüfen. Ein anderes Gerät im selben
Netzwerk kann sich unter demselben Namen melden.

Akzeptiert, weil die Erkennung im Netzwerk grundsätzlich so arbeitet. Das tut
die Integration dagegen: Das gefundene Gerät wird mit seiner Adresse
angezeigt und muss bestätigt werden, bevor sich etwas eingeben lässt, zwei
Geräte mit demselben Namen stehen nebeneinander in der Liste, und das Token
wird erst nach der Bestätigung eingegeben. Prüfen Sie die Adresse, bevor Sie
fortfahren, oder tragen Sie die Adresse von Hand ein.
