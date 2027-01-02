# Nexus-Handoffs: Validierung

Lokale TokenGuard-Handoffs verwenden Schema-Version 1. `HandoffStore.load(handoff_id)` liest einen Datensatz ausschließlich anhand seiner UUID-Hex-ID und validiert ihn, ohne eine Aufgabe fortzusetzen oder einen Agenten zu starten.

- Unbekannte Schema-Versionen und zusätzliche oder fehlende Felder werden abgewiesen.
- Doppelte JSON-Schlüssel, ungültige UTF-8-Daten und beschädigtes JSON werden abgewiesen.
- Dateien müssen reguläre Dateien sein und dürfen 64 KiB nicht überschreiten.
- Symlink-Dateien werden mit `O_NOFOLLOW` (sofern verfügbar) abgewiesen.
- Pflichtfelder, Typen, Tokenmetriken, Status und Notizen werden geprüft.
- `created_at` muss eine ISO-8601-Zeitzonenangabe enthalten; naive lokale Zeitstempel werden abgewiesen, damit Zeitpunkte auf Android/Termux und Linux eindeutig bleiben.
- Handoffs bleiben lokal; es gibt keine Modellumschaltung oder automatische Wiederaufnahme.

Das Schema ist bewusst strikt: Eine zukünftige inkompatible Änderung benötigt eine neue Schema-Version und eine explizite Migration. Laden ist nur eine lesende Validierung und ersetzt keine Nutzerfreigabe zur Fortsetzung.

## Begrenzte Übersicht

`HandoffStore.list_recent(limit=20)` liefert höchstens 100 kompakte Einträge für eine spätere lokale Dashboard-Ansicht. Zum Schutz vor Ressourcenerschöpfung zählt die Methode Verzeichniseinträge inkrementell und bricht beim 1.001. Eintrag ab; sie materialisiert keine unbegrenzt große Namensliste und öffnet vorher keine Handoff-Dateien. Jeder Dateiname wird gegen das UUID-Hex-Schema geprüft und jeder Datensatz erneut über `load()` validiert. Ungültige Dateien erscheinen nur mit ID und `validation_status=invalid`; ihre Inhalte werden nicht ausgegeben. Gültige Übersichten enthalten nur ID, Validierungsstatus, Zeitstempel, Modellkennung und Status. Das möglicherweise sensible Aufgabenfeld `goal` wird bewusst nicht in die Übersicht kopiert; bei Bedarf bleibt es ausschließlich im einzeln validierten Quelldatensatz. Die Methode ist rein lesend und setzt keine Aufgabe fort. Fehlende Handoff-Verzeichnisse ergeben eine leere Liste; unsichere Verzeichnisse werden abgewiesen.

## Lokale Datenwurzel

Beim Erzeugen eines `HandoffStore` wird der konfigurierte letzte Pfadbestandteil geprüft: Ist die Datenwurzel selbst ein symbolischer Link, wird die Initialisierung mit `ValueError` abgewiesen, bevor Handoff-Dateien gelesen oder geschrieben werden. Dadurch kann eine versehentlich als Link konfigurierte Datenwurzel nicht unbemerkt auf ein anderes Verzeichnis umleiten.

Die Prüfung betrifft nur den konfigurierten Wurzelpfad selbst. Symlink-Komponenten in übergeordneten Android-/Termux-Speicherpfaden bleiben möglich; der kanonische Pfad wird anschließend aufgelöst. Die bestehenden Prüfungen für `metadata/` und `metadata/handoffs/` bleiben zusätzlich aktiv.


Die Sortierung normalisiert gültige ISO-8601-Zeitstempel vor dem Vergleich nach UTC. Damit bleibt die Reihenfolge auch dann chronologisch korrekt, wenn importierte oder ältere Datensätze unterschiedliche, aber gültige UTC-Offsets enthalten. Ungültige Handoffs ohne validierten Zeitstempel bleiben am Ende der Liste.


## Python-Kompatibilität der UTC-Sortierung

Die Sortierung verwendet bewusst `datetime.timezone.utc` statt `datetime.UTC`: Der Alias `datetime.UTC` steht erst ab Python 3.11 zur Verfügung. Die gezielten Ruff-Ausnahmen `UP017` an den beiden UTC-Verwendungen halten die Implementierung mit dem unterstützten Python 3.10 kompatibel; die Zeitzonen-Normalisierung bleibt unverändert.


## Nicht blockierendes Öffnen lokaler Handoffs

Handoff-Dateien werden mit `O_NOFOLLOW` und, sofern vom Betriebssystem bereitgestellt, `O_NONBLOCK` geöffnet. Dadurch kann ein manipuliertes FIFO (Named Pipe) den lesenden Dashboard-/Nexus-Prozess nicht beim Öffnen blockieren. Nach dem Öffnen wird weiterhin per `fstat` geprüft, dass das Objekt eine reguläre Datei ist und die 64-KiB-Grenze einhält. Auf POSIX-Systemen deckt `tests/test_handoff_listing.py` diesen Fall mit einer FIFO-Regression ab; Plattformen ohne `os.mkfifo` überspringen ausschließlich diesen plattformspezifischen Test.


## Begrenzung verschachtelter JSON-Strukturen

Auch syntaktisch beschädigte oder extrem tief verschachtelte JSON-Inhalte gelten als nicht vertrauenswürdige Daten. Wenn der Python-JSON-Parser bei der Rekursionstiefe `RecursionError` auslöst, wandelt `HandoffStore.load()` dies in denselben kontrollierten `ValueError`-Fehler wie anderes fehlerhaftes JSON um. Dadurch bricht die schreibgeschützte Übersicht nicht mit einer unbehandelten Rekursionsausnahme ab. Der Regressionstest verwendet einen kleinen, innerhalb des 64-KiB-Dateilimits liegenden verschachtelten JSON-Wert; es wird kein Inhalt ausgeführt oder verändert.


## Strikte Eingabeprüfung beim Erstellen

`HandoffStore.create()` validiert Eingabetypen vor dem Anlegen des Metadatenverzeichnisses oder einer Datei. Ziel und Modell müssen nichtleere Zeichenketten sein; Tokenzahlen und Kontextfenster müssen echte Ganzzahlen (keine booleschen Werte oder Fließkommazahlen) sein. Die Nutzungsquote muss eine endliche Zahl zwischen 0 und 10 sein. Ungültige Eingaben werden einheitlich mit `ValueError` abgewiesen. So kann `create()` keine Datei schreiben, die anschließend wegen abweichender Feldtypen durch `load()` abgelehnt würde.


## Dashboard-Leseendpunkt

Das lokale Dashboard stellt GET /api/handoffs als reine Leseansicht bereit. Der Endpunkt nutzt HandoffStore.list_recent(limit=20) und liefert höchstens 20 validierte, datensparsame Zusammenfassungen. Das Feld goal und andere Aufgabeninhalte werden nicht ausgegeben. Ein unsicherer oder nicht verfügbarer Handoff-Speicher führt zu HTTP 503 mit einer generischen Fehlermeldung; lokale Pfad- oder Dateidetails werden nicht offengelegt. Der Endpunkt startet keine Agenten, setzt keine Aufgaben fort und bietet keine Schreib- oder Freigabeaktion an. Die bestehenden Loopback- und Host-Header-Prüfungen des Dashboards gelten unverändert.

## Größenprüfung vor dem Schreiben

`HandoffStore.create()` prüft zunächst dieselben 16.384-Zeichen-Grenzen für `goal` und `model` wie der Ladevorgang, serialisiert anschließend den vollständigen Datensatz vor dem Anlegen des Metadatenverzeichnisses und prüft die tatsächliche UTF-8-Bytegröße gegen das 64-KiB-Limit, das auch beim Laden gilt. Nicht darstellbare UTF-8-Zeichen und zu große serialisierte Inhalte werden mit `ValueError` abgewiesen. Dadurch kann das Erstellen keinen Handoff hinterlassen, den `load()` wegen seiner Dateigrößen- oder UTF-8-Grenze anschließend nicht lesen könnte. Bei ungültiger Eingabe wird kein Verzeichnis und keine temporäre Datei angelegt.
