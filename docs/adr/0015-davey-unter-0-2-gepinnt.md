# ADR 0015: `davey` unter 0.2 gepinnt (Sprachverschlüsselung DAVE)

- **Status:** Akzeptiert
- **Datum:** 2026-12-10

## Kontext

Am 10.12.2026 „spielte" der Bot, Discord zeigte den grünen Ring, aber niemand im Channel hörte etwas. Aus Sicht des
Bots war alles gesund: `/debug` meldete `playing: true`, laufende Position, `poller_dead: null`, 51 ms Voice-Latenz;
`bot.log` ohne Warnung; ffmpeg lieferte durchgehend; der Bot war bei Discord weder server- noch selbst-stumm.

Ursache war die Sprachverschlüsselung. Discord verlangt Ende-zu-Ende-Verschlüsselung für Voice (DAVE); discord.py
nutzt dafür die Bibliothek `davey`, die über `discord.py[voice]` mitkommt — dort ohne Obergrenze (`davey>=0.1.0`).
Beim Neuanlegen der venv am 08.12.2026 zog `install.bat` deshalb `davey` 0.2.0. Diese Version leitet die Schlüssel
einer neuen Epoche nicht mehr in `process_commit()`/`process_welcome()` ab, sondern erst in `prepare_transition()` /
`execute_transition()` — Aufrufe, die discord.py 2.7.1 nicht kennt. Der Bot verschlüsselt dann mit Schlüsseln, die
die Zuhörer nicht haben; ihre Clients verwerfen die Pakete stumm. Es gibt keine Exception und keine Log-Zeile,
`can_encrypt` bleibt `True` (Rapptz/discord.py#10557, Unterstützung für 0.2 steht aus: #10548).

Die Fehlersuche lief zunächst ins Leere, weil das globale Python geprüft wurde (dort lag `davey` 0.1.4). Der Bot
läuft aber aus `venv\` im Repo; der Unterschied fiel erst über `ExecutablePath` des laufenden Prozesses auf.

## Entscheidung

`requirements.txt` pinnt `davey==0.1.7` — die neueste Version der 0.1-Reihe, deren Schnittstelle zu discord.py 2.7.1
passt. Der Pin steht dort mit Begründung, weil `install.bat` mit `--upgrade` installiert und ein offener Bereich die
Bibliothek bei jeder Neuinstallation wieder auf die neueste Version höbe.

## Konsequenzen

- Seit 23.12.2026 hängt auch der Sprachempfang daran: `cogs/voice_sink.py` entschlüsselt über `dave_session.decrypt()`.
- Der Pin wird erst gelöst, wenn eine discord.py-Version `davey` 0.2 unterstützt (#10548) — dann beide zusammen
  anheben und mit einem zweiten Zuhörer prüfen, der **nach** Wiedergabestart beitritt (dort bricht der Ton zuerst).
- „Grüner Ring, kein Ton" hat damit drei bekannte Ursachen: Gateway-Abbruch, toter Voice-Poller
  ([voice-connection.md](../architecture/voice-connection.md)) und ein unpassendes `davey`. Nur die ersten beiden
  erkennt der Bot selbst; die dritte zeigt sich ausschließlich an der Paketversion.
- Paketstände immer in der Umgebung prüfen, aus der der Bot läuft: `venv\Scripts\python.exe -m pip list`.
- Ein Paket mit nativer DLL lässt sich bei laufendem Bot installieren, wirkt aber erst nach `!restart`; pip hinterlässt
  dabei einen Ordner `~<name>` in `site-packages`, der danach gelöscht werden kann.
