# ADR 0016: Musik nach der Sprachausgabe der DM-Bridge an der Hörposition fortsetzen

- **Status:** Akzeptiert (Entscheidung von Tobi, 23.12.2026)
- **Datum:** 2026-12-23

## Kontext

`/speak` stoppt laufende Musik ([ADR 0008](0008-dm-bridge-blocking-speak-ohne-callback.md)). Danach blieb die Wiedergabe hängen: `play_next` stieg am `dm_speaking`-Gate aus, `is_playing` blieb `True`, obwohl nichts lief (Audit 2026-12-23, B-01). Offen war, was nach der Sprachausgabe passieren soll. Der DM-Bot spricht satzweise, jeder Satz ist ein eigener `/speak`-Aufruf mit einer Lücke dazwischen.

## Entscheidung

- Der unterbrochene Song setzt **an der Hörposition** fort (1 s Überlappung), sobald `DM_RESUME_SECONDS` (Default 5) lang kein weiteres `/speak` kam. Jedes neue `/speak` beginnt die Ruhezeit neu.
- `/speak` bleibt unverändert: es blockiert bis zum Ende seiner Wiedergabe und liefert dieselbe Antwort. Erst danach startet ein Timer-Task.
- Während der Sprachausgabe und in der Ruhezeit (`_dm_hold` gesetzt) startet `play_next` nichts. Ein Start, der dort abprallt (`!p`, Track-Ende, `!resume`), wird nach der Ruhezeit nachgeholt.
- **Radio** hat keine Position: der Sender startet neu. Wünscht sich in der Zwischenzeit jemand einen Song, löst der den Sender ab.
- **Pausiertes bleibt pausiert:** Der Song wartet mit seiner Position vorn in der Queue, `!resume` oder der Button setzt ihn fort. Ein pausierter Sender bleibt still.
- `!stop`, `!x` und `!clear` während der Sprachausgabe oder in der Ruhezeit sagen das Fortsetzen ab.
- Die Position hängt am Queue-Eintrag (dem Tupel-Objekt), nicht an der URL wie bei `!seek`: Die Ruhezeit ist lang genug, dass jemand die Queue umbaut. Ein `!next` in dieser Zeit spielt zuerst, der unterbrochene Song danach weiter an seiner Position.

## Verworfen

- **Song von vorn:** bei jeder Unterbrechung hörte man denselben Anfang.
- **Nächsten Queue-Song starten:** der unterbrochene Song ginge verloren.
- **Still bleiben und nur `is_playing` zurücksetzen:** jemand müsste nach jeder Sprachausgabe von Hand fortsetzen. Als Sicherheitsnetz bleibt dieser Schritt trotzdem drin: scheitert das Fortsetzen, hängt der Bot nicht.
- **Sofort nach jedem `/speak` fortsetzen:** die Musik spielte zwischen zwei Sätzen kurz an.

## Konsequenzen

- Code: `cogs/music_dm_resume.py` (`DmResumeMixin`); die Bridge ruft nur `dm_speech_begin(vc)` und `dm_speech_end()`.
- Ein `/speak`, das in das erneute Auflösen des Songs fällt, stellt ihn am zweiten Gate von `play_next` samt Position zurück.
- Fortsetzen ist kein neuer Hördurchgang und zählt nicht erneut für `!score`.
- Livestreams gehen am Live-Punkt weiter.
- Die Wartezeit ist ein Kompromiss: Spielt die Musik zwischen zwei Sätzen an, muss `DM_RESUME_SECONDS` größer werden.
- Geprüft nur mit Fakes (`tests/test_dm_speech_interrupt.py`), nicht mit echter Wiedergabe und echtem DM-Bot.
