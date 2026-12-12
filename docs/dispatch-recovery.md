# Wiederanlauf nach unklarer Sendung

Der Host startet mit geschlossener Sendefreigabe. Ein gespeicherter Modulschalter darf erst nach einem bestätigten Prisma-Snapshot zur Auswertung führen. Alle Tests in diesem Paket verwenden synthetische Ziele.

## Was bei einem Ausfall passiert

1. Hoheit, Katalog, indirekte Auswirkungen und das enge Testprofil werden vor dem Versand geprüft. Bei Einmalaktionen wird zuerst die Kennung reserviert. Bei einem Abbruch gibt es deshalb keine garantierte Ausführung, aber auch keine automatische Wiederholung.
2. Vor dem Aufruf schreibt der Kern eine Sperre für Plugin und logische Ressource in PostgreSQL. Scheitert der Schreibvorgang, wird nicht gesendet. Vor der Übergabe an den Socket prüft der Kern erneut Freigabe, Generation, Bindung, Frist und konkurrierende Ansprüche.
3. Erst nach dokumentierter Rückmeldung darf die Sperre fallen. Fehlende Quittung, ungeklärte Herkunft oder ein Abbruch dazwischen lassen sie auch nach dem Neustart bestehen. Eine explizite Ablehnung der Herkunftsanmeldung bleibt von einem unbekannten Ergebnis unterscheidbar. Die Quittung bestätigt keine Gerätewirkung.
4. Eine neue Zielbindung entwertet die alte Rückmeldung für den Fachkern. Das Journal behält den Versuch mit seiner ursprünglichen Zielentität. Der Kern setzt am alten Ziel nichts zurück. Eine unsichere logische Ressource bleibt bis zur manuellen Prüfung gesperrt.

## Bedienung und Grenzen

Prüfe bei einer Sperre zuerst den letzten Versuch, seine Herkunftsanmeldung und den Ist-Zustand. Nur eine bewusste Aktivierung nach dem Pausieren hebt die Sperre auf. Die globale Freigabe und ein automatischer Wiederanlauf heben sie nicht auf. Ein Absturz vor der tatsächlichen Übergabe kann ebenfalls eine Prüfung erfordern.

Die neue Tabelle in `003_dispatch_guards.sql` bleibt bei einer Rückkehr auf ältere App-Versionen eine zusätzliche Migration. Die bisherige Migrationsprüfung verweigert unbekannte Versionen. Vor einer späteren Installation Sicherung und Wiederherstellung getrennt testen.

Migration 014 legt vorsorglich `__upgrade__` für jedes bereits gespeicherte Plugin an. In Beta 4 konnte selbst ein unprotokollierter Ausgang ungeklärt sein. Der Hinweis in der Pluginliste gilt dann für alle Ressourcen. Prüfe den alten Verlauf und die zwischenzeitlichen Zustände. Bei offenem Ausgang bleibt die Freigabe aus. Aktivierung, Entsperrbeleg und Aufhebung aller Sperren bilden eine Transaktion. [Probe und Rückkehr zu Beta 4](rc-korrekturen.md)

## Noch offen

Für mehrere echte Aktoren fehlen der bestätigte Prisma-Vertrag zur gemeinsamen Bindung von Ziel, Ist und Herkunft sowie eine geprüfte Parametrisierung je Wirkung. Das Testprofil erlaubt weiter nur direkte Ein/Aus-Aufrufe auf der einzelnen verifizierten Testentität. Gruppen, Skripte und Szenen erhalten keine pauschale Freigabe. Der physische Test in Home Assistant steht separat aus.
