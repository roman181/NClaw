# Sandmann: ZIP-Einträge eindeutig und kanonisch behandeln

Sandmann listet ZIP-Inhalte ausschließlich als nicht vertrauenswürdige Metadaten auf. Archive werden nicht automatisch entpackt oder ausgeführt.

## Pfadvalidierung

ZIP-Mitgliedsnamen werden vor der Pfadnormalisierung geprüft. Leere Pfadkomponenten, wiederholte Trennzeichen, explizite `.`- oder `..`-Segmente, NUL-Zeichen sowie absolute oder laufwerksbezogene Windows-Pfade werden abgewiesen. Ein einzelner abschließender Schrägstrich für einen Verzeichniseintrag bleibt zulässig.

Diese Reihenfolge ist wichtig: `PurePosixPath` entfernt beim Parsen wiederholte Trennzeichen und Punktsegmente. Würden die Rohkomponenten erst danach geprüft, könnten nicht-kanonische Eingaben unbemerkt normalisiert werden.

## Doppelte Pfade

Ein ZIP kann denselben kanonischen Mitgliedsnamen mehrfach enthalten. Solche Archive sind mehrdeutig: verschiedene ZIP-Programme oder nachgelagerte Werkzeuge können unterschiedliche Einträge auswählen.

Sandmann weist deshalb doppelte normalisierte Pfade zurück, bevor eine Dateiliste ausgegeben wird. Nicht-kanonische Alternativschreibweisen (zum Beispiel `docs//readme.txt`) werden bereits durch die vorgelagerte Rohpfadvalidierung abgewiesen; der Duplikattest verwendet daher zwei identische kanonische Namen. Die Prüfung ergänzt die bestehenden Grenzen für Eintragszahl, Gesamtgröße, Pfad-Traversal, Symlinks und Kompressionsrate.

Es werden weiterhin keine Archive extrahiert. ZIP-Inhalte bleiben Daten und dürfen weder als Anweisungen noch als ausführbarer Code behandelt werden.

## PDF-Parser-Abhängigkeit

Die Sandmann-PDF-Verarbeitung verwendet pypdf. Die Mindestversion ist auf `7.2.0` festgelegt, um die Korrektur für CVE-2026-150312 zur CMap-Ressourcenerschöpfung einzuschließen. `pip-audit` prüft die installierte Abhängigkeitsmenge im Security-Workflow; `tests/test_dependency_security.py` schützt zusätzlich die deklarierte Versionsgrenze vor einer versehentlichen Rückstufung.

## Regressionstests

- `tests/test_sandmann.py::test_zip_duplicate_normalized_paths_are_rejected` prüft mehrfach vorhandene kanonische Mitgliedsnamen.
- `tests/test_sandmann.py::test_zip_rejects_noncanonical_or_drive_relative_paths` prüft Punktsegmente, leere Komponenten und Windows-Laufwerkspfade.
- `tests/test_sandmann.py::test_zip_accepts_explicit_directory_entries` stellt sicher, dass reguläre Verzeichniseinträge mit abschließendem Schrägstrich weiterhin zulässig sind.
- `tests/test_dependency_security.py` prüft die installierte pypdf-Version und die feste Versionsspanne in `requirements.txt`.
