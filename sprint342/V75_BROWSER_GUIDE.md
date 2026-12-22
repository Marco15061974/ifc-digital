# IFC Digital V7.5 – automatisierte Browsertests

Ausgangspunkt: V7.4.1 vom 21.12.2026, Commit
`ccb9a8fc8ce0db94a35336ab6273578644877802`, Branch
`sprint342-user-management-v7`, Repository `Marco15061974/ifc-digital`.
Der bestehende Actions-Durchlauf Nr. 4 ist erfolgreich. Sein Schritt für die
115 Regressionstests und die anschließende Datenbereinigung ist grün.

Dieses Paket ergänzt Tests. Die Anwendungsdateien, die bestehenden Tests und
der bisherige Workflow bleiben unverändert. Kein Merge, kein Deployment.

## Prüfumfang

Jedes Szenario läuft einmal mit 1280 × 800 CSS-Pixeln und einmal mit
800 × 1280 CSS-Pixeln und Touch-Eingaben. Das sind 34 Tests.
Dies ist eine Browseremulation und kein Hardwaretest des Samsung-Tablets.

| Nr. | Ablauf | Erwartung |
|---|---|---|
| 1 | Nicht angemeldet | Verwaltungsaktionen gesperrt, API liefert 401 |
| 2 | Gültige Anmeldung mit Sonderzeichen im Testpasswort | 200, angemeldeter Benutzer sichtbar, Passwortfeld geleert |
| 3 | Falsches Passwort | 401, keine Sitzung |
| 4 | Inaktives Konto | 401, keine Sitzung |
| 5 | Admin lädt Benutzer | Fünf fiktive Konten sichtbar, keine Passworthashes |
| 6 | Monteur öffnet Benutzerverwaltung | 403, keine Benutzerliste; Anlage per API ebenfalls 403 |
| 7 | Benutzeranlage abbrechen | Formular geleert, keine Anlage |
| 8 | Benutzer anlegen | 201, inaktiv, intern, ohne Passwort und Rollen; Audit-Eintrag vorhanden |
| 9 | Vorhandene E-Mail erneut anlegen | 409, kein zusätzliches Konto |
| 10 | Name besteht nur aus Leerzeichen | Fehlermeldung, kein zusätzliches Konto |
| 11 | Ungültige E-Mail | HTML-Formularprüfung verhindert Anlage |
| 12 | Monteur, zugewiesenes Projekt, Leserecht | 200, bestätigte Serverberechtigung |
| 13 | Admin, nicht zugewiesenes Projekt | 403 |
| 14 | Monteur, Finanzzugriff | 403 |
| 15 | Admin verliert Verwaltungsrecht während der Sitzung | Nächster Abruf 403, Liste geleert, Anlageformular geschlossen |
| 16 | Abmeldung | 200, Oberfläche geleert, bisheriges Sitzungstoken anschließend 401 |
| 17 | Seite neu laden | Neue Anmeldung nötig, keine gespeicherte Sitzung in der Oberfläche |

Die Rollenübersicht unter „Berechtigungen“ ist in V7.4.1 nur eine Vorschau.
Die Tests prüfen echte Projektberechtigungen über die Oberfläche „Projekte“.
Sie testen die unveränderte Oberfläche mit echten HTTP-Anfragen und PostgreSQL.
Es gibt keine simulierten Login- oder Verwaltungsantworten.

## Schritt 1 – bestehenden Codespace prüfen

Am Samsung-Tablet Chrome öffnen, bei GitHub den vorhandenen Codespace
**vigilant fiesta** öffnen. Keinen neuen Codespace anlegen.
Im bestehenden Terminal den kompletten Block einfügen:

```bash
cd /workspaces/ifc-digital
git status --short --branch
git log -1 --oneline
```

Erwartet: Branch `sprint342-user-management-v7`, Commit `ccb9a8f` und keine
ungesicherten Änderungen. Abweichungen zuerst gemeinsam prüfen. Nicht mit
`git reset`, `git clean`, Containerlöschung oder erneutem Klonen beheben.

## Schritt 2 – neue Dateien übernehmen

Den Installationsblock aus dem mitgelieferten Kopierdokument vollständig in
das Terminal kopieren. Der Block führt den Installer direkt aus.
Keine Passwörter von Hand eingeben.

Der Installer kontrolliert Branch, vollständigen Commit und Arbeitsverzeichnis.
Er legt ausschließlich die fünf neuen Paketdateien an. Bestehende abweichende
Dateien werden nicht überschrieben; bei anderen lokalen Änderungen stoppt er.
Eine Wiederholung mit bereits identischen Paketdateien ist möglich.
Er startet keine Tests, erstellt keinen Commit und führt keinen Push aus.

Neue Dateien:

- `.gitignore`
- `sprint342/browser_requirements_v75.txt`
- `sprint342/browser_v75.py`
- `sprint342/V75_BROWSER_GUIDE.md`
- `.github/workflows/ifc-digital-v75-browser-test.yml`

## Schritt 3 – getrennte Python-Umgebung einrichten

Jeden Block einzeln ausführen und auf Abschluss warten:

```bash
python -m venv .venv-browser-v75
```

```bash
.venv-browser-v75/bin/python -m pip install -r sprint342/browser_requirements_v75.txt
```

```bash
.venv-browser-v75/bin/python -m playwright install --with-deps chromium
```

Die letzte Zeile installiert Chromium und dessen Linux-Abhängigkeiten im
Codespace. Sie öffnet keinen Browser und verändert keine Projektdaten.
Bei einer Fehlermeldung hier anhalten und die Meldung zeigen. Nicht auf
einen öffentlichen Browserport ausweichen.

## Schritt 4 – lokal testen

```bash
.venv-browser-v75/bin/python -B -m sprint342.browser_v75
```

Der Runner startet einen eigenen temporären Docker-Container mit PostgreSQL 18.
Er nutzt nur `127.0.0.1:55433`, Datenbank `ifc_browser_test`, Benutzer
`ifc_browser` und fiktive `@ifc.example`-Konten.
Die Original- und Recovery-Container sowie die Testdatenbank auf Port 55432
bleiben erhalten. Ist Port 55433 belegt, stoppt der Runner.

Der HTTP-Server erhält einen freien lokalen Port. Browser und API laufen
vollständig im Codespace. Portfreigaben und manuelle GitHub-Anmeldungen im
Testbrowser sind nicht erforderlich.

Die Datenbank muss vor dem ersten Start leer sein. Jeder Test erhält eine
frische Datengrundlage. Nach jedem Test werden nur die Daten der eigenen
frisch angelegten Browserdatenbank bereinigt; am Ende wird der eigene
temporäre Container gestoppt und automatisch entfernt.
Der Runner löscht keine vorhandenen Docker-Container oder Volumes.

Erwartetes Ergebnis: `"status": "PASS"`, `"run": 34`, keine Fehler,
keine übersprungenen Tests und `"fixture_cleanup": true`.
Die Berichte stehen unter `browser-results-v75/tests.txt` und
`browser-results-v75/summary.json`. Diese Dateien und die virtuelle
Python-Umgebung sind von Git ausgeschlossen.

`--database-ready` ist für den neuen CI-Workflow vorgesehen. Im Codespace
den normalen Befehl ohne diese Option verwenden.

## Schritt 5 – Änderungen prüfen

```bash
git status --short
git diff --check
git diff -- .github/workflows/ifc-digital-v7-test.yml
```

Der letzte Befehl darf keine Änderung zeigen. Auch Anwendungsdateien und
bisherige Testdateien dürfen nicht verändert sein. Es werden ausschließlich
die fünf oben genannten neuen Dateien übernommen.

## Schritt 6 – nach gemeinsamer Kontrolle sichern

```bash
git add .gitignore sprint342/browser_requirements_v75.txt sprint342/browser_v75.py sprint342/V75_BROWSER_GUIDE.md .github/workflows/ifc-digital-v75-browser-test.yml
git diff --cached --check
git diff --cached --stat
```

Nach Prüfung der fünf Dateien:

```bash
git commit -m "Sprint 342 V7.5 - Automated browser regression tests"
git push origin sprint342-user-management-v7
```

Auf GitHub unter „Actions“ müssen anschließend beide Workflows erfolgreich
sein: der bisherige Workflow mit 115 Regressionstests und der neue Workflow
mit 34 Browsertests. Der neue Workflow verwendet Python 3.14.2,
PostgreSQL 18 und den zu Playwright 1.62.0 gehörenden Chromium-Browser.

Der neue Workflow erzeugt einen Bericht als Actions-Artefakt mit sieben
Tagen Aufbewahrung. Er enthält keine Traces oder gespeicherten Sitzungen.
Es gibt keinen Merge- oder Deployment-Schritt.

## Grenzen der Prüfung

Die Browserprüfungen laufen am lokalen Server und testen keine private
GitHub-Codespaces-Anmeldeseite. Die bestehende Freigabe des privaten
Codespace-Ursprungs bleibt unverändert. Netzwerkfehler, Ablauf der
Sitzungszeit sowie parallele oder verspätete Serverantworten werden durch
dieses erste Browserpaket nicht vollständig abgedeckt.

Ein erfolgreicher lokaler Lauf ist keine vollständige Sicherheits- oder
Produktionsfreigabe. Erst der Lauf im Codespace und die beiden Actions-Läufe
bestätigen die neue Paketversion in der vorgesehenen Umgebung.
