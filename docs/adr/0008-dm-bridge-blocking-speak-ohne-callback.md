# ADR 0008: DM-Bridge — blockierendes `/speak` ohne Rück-Callback

- **Status:** Akzeptiert
- **Datum:** 2026-06-04 (Commits `a162648`, `249cc38`; `dm_speaking`-Flag: `82393da`, 2026-06-05)

## Kontext

Ein separater DM-Bot (AI dungeon master) soll diesen Bot über HTTP sprechen lassen. Der DM-Bot braucht ein Fertig-Signal; gleichzeitig darf die Musik-Wiedergabe dem DM-Voice-Client nicht in die Quere kommen.

## Entscheidung

- `/speak` is **blocking** — the HTTP response is the only done-signal; `_speak_lock` serializes calls, stops running music first.
- No callback back to the DM-Bot by design — feedback-loop protection lives entirely in the DM-Bot.

## Konsequenzen

- The `bot.dm_speaking` flag tells the music cog it doesn't own the voice client right now: `play_next()` checks it and exits early so the `after_playing` callback can't restart music mid-DM-speech.
- Transportmodi, Auth und Endpoints → `docs/architecture.md` → *Cogs & Module* (`cogs/dm_bridge.py`).

**Stand 2026-12-23:** Was nach der Sprachausgabe mit der gestoppten Musik passiert, regelt [ADR 0016](0016-musik-nach-dm-sprachausgabe-fortsetzen.md). Blockieren und Antwort von `/speak` sind davon unberührt.
