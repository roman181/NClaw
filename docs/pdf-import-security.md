# PDF-Import-Sicherheit

Sandmann liest PDF-Dateien ausschließlich zur Text-Extraktion. PDFs und ihre Inhalte
bleiben nicht vertrauenswürdige Daten; extrahierter Text wird niemals als Code
ausgeführt oder als Skill aktiviert.

## pypdf-Sicherheitsgrenze

Die Abhängigkeit ist auf `pypdf>=7.2.0,<8.0` begrenzt. Versionen vor 7.2.0
sind von **CVE-2026-150312** betroffen: manipulierte CMap-Einträge konnten beim
Tokenisieren übermäßigen Speicherverbrauch auslösen, bevor die Größenprüfung
griff. Version 7.2.0 enthält die Korrektur.

Die Regressionstests in `tests/test_dependency_security.py` prüfen sowohl
die installierte pypdf-Version als auch die Mindest- und Obergrenze in
`requirements.txt`. Der Security-Workflow führt zusätzlich
`pip-audit -r requirements.txt` aus.

Die Versionsanhebung ersetzt nicht die bestehenden Sandmann-Grenzen: PDF-Text
wird nur aus maximal 100 Seiten extrahiert und auf 2 MiB begrenzt. Es erfolgt
kein automatisches Entpacken, keine Ausführung und keine externe Übertragung.
