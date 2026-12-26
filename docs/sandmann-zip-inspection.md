# Sandmann: ZIP-Einträge eindeutig behandeln

Sandmann listet ZIP-Inhalte ausschließlich als nicht vertrauenswürdige Metadaten auf. Archive werden nicht automatisch entpackt oder ausgeführt.

## Doppelte Pfade

Ein ZIP kann denselben logischen Pfad mehrfach enthalten. Zusätzlich können unterschiedliche Schreibweisen nach der Pfadnormalisierung auf denselben Eintrag zeigen (zum Beispiel `docs/readme.txt` und `docs//readme.txt`). Solche Archive sind mehrdeutig: verschiedene ZIP-Programme oder nachgelagerte Werkzeuge können unterschiedliche Einträge auswählen.

Sandmann weist deshalb doppelte normalisierte Pfade zurück, bevor eine Dateiliste ausgegeben wird. Die Prüfung ergänzt die bestehenden Grenzen für Eintragszahl, Gesamtgröße, Pfad-Traversal, Symlinks und Kompressionsrate.

Es werden weiterhin keine Archive extrahiert. ZIP-Inhalte bleiben Daten und dürfen weder als Anweisungen noch als ausführbarer Code behandelt werden.

## Regressionstest

`tests/test_sandmann.py::test_zip_duplicate_normalized_paths_are_rejected` erstellt ein Archiv mit zwei Namen, die auf denselben normalisierten Pfad abgebildet werden, und erwartet die kontrollierte Zurückweisung.
