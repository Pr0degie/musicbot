# Security & YouTube-Cookies

[← Architektur-Übersicht](../architecture.md)

## Security

Grundsatz (Flag-Defaults = Altverhalten, `allowed_mentions=none()`-Ausnahme, Owner-Garantie, Check-Verhalten
in Tests) → [ADR 0004](../adr/0004-security-flags-default-altverhalten.md). Die Flags:

- **`URL_VALIDATION`** = `off` | `warn` (Default) | `block` — SSRF-Schutz (`utils/url_check.py`) für `!p`/`!next`/`!now
  <url>` (vor der ersten yt_dlp-Abfrage), `!next url||titel`, `!radio <url>`, `!pl add <name> <url>` und `!pl import <url>`. Nur http/https; Hostname darf nach DNS-Resolve nicht auf
  nicht öffentliche IPs zeigen (privat, loopback, link-local, Carrier-Grade-NAT 100.64.0.0/10 – dort liegen
  Tailscale-Adressen –, Multicast, reserviert; `_is_internal`). `warn` spielt wie bisher + Warnung in Log/Channel; `block` lehnt mit
  i18n-Meldung ab. Nicht auflösbare Hosts gelten als ok (Stream scheitert ohnehin). `!radio` speichert neue
  Sender erst, wenn ihr Stream `RADIO_SAVE_AFTER_SECONDS` (5 s) Ton geliefert hat (`_save_station_when_stable`).
- **`REQUIRE_SAME_VOICE`** = `false` (Default) | `true` — Wiedergabe-steuernde Commands (`!s`, `!stop`,
  `!clear`, `!eq`, `!seek`, `!now`, `!remove`, `!move`, `!shuffle`, `!x`, `!resume`, `!loop`, `!replay`) erfordern
  denselben Voice-Channel wie der Bot (`utils/checks.py` → `require_same_voice()`). Dasselbe gilt für die Buttons:
  jede Schaltfläche der Now-Playing-Karte (zentral in `MusicControlView`), der Rückgängig-Button, die
  Aktionen der `!q`-Ansicht und die Alternativ-Buttons der Suche (`SearchAutoplayView`). Bot nicht in Voice → kein Check.
  Einzelheiten und Randfälle → *REQUIRE_SAME_VOICE im Detail* unten.
- **`ADMIN_ROLE_ID`** = leer (Default = kein Gating) | Rollen-ID — `!radio delete/rename`, `!pl rename/delete` und `!listen` (inline
  `check_admin()`; die Menü-Buttons und der 🎙️-Knopf über `check_admin_interaction()`), `!reloadcookies`, `!format` (`require_admin()`) nur für diese Rolle oder den Owner.
- **`!loadq`** validiert ohne Flag (nur Fehlerpfad geändert): Datei muss Liste von `[url,
  titel]`-String-Paaren sein (`_is_valid_playlist` in `music_queue_io.py`), max. `HARD_PLAYLIST_LIMIT`
  Einträge — sonst i18n-Fehlermeldung statt Traceback. Valide saveq-Dateien laden unverändert.

### REQUIRE_SAME_VOICE im Detail

**Ein Mechanismus.** Kern ist `same_voice_allowed(bot, author, vc)`; aufgerufen wird er nur über drei Formen in
`utils/checks.py`, alle mit derselben Meldung `error.same_voice_required`:

- `require_same_voice()` — Decorator für Commands, die immer die Wiedergabe steuern.
- `check_same_voice(ctx)` — dasselbe als direkter Aufruf für Commands, bei denen nur ein Teil der Zweige die
  Wiedergabe anfasst (`!radio`, `!j`, `!l`, `!p`/`!next` bei Radio). Meldung im Channel.
- `check_same_voice_interaction(interaction, vc)` — für Buttons/Menüs: geprüft wird, **wer geklickt hat**
  (`interaction.user`), die Absage ist ephemer und beantwortet die Interaktion.

Bei Flag aus kehren alle drei zurück, ohne `ctx`/`interaction` anzufassen (kein `is_owner()`-Aufruf).

**Was geprüft wird, was nicht:**

| Einstiegspunkt | Flag an |
|---|---|
| `!s`, `!stop`, `!clear`, `!eq`, `!seek`, `!now`, `!remove`, `!move`, `!shuffle`, `!x`, `!resume`, `!loop`, `!replay` | geprüft (Decorator) |
| Now-Playing-Karte (alle Buttons), Rückgängig, `!q` Entfernen/Als Nächstes, Alternativ-Buttons der Suche | geprüft (Klicker) |
| `!radio <Nr/Name/URL>` | geprüft – der Sender löst die laufende Wiedergabe ab |
| `!radio` (Liste), `!radio delete/rename` | frei – keine Wiedergabe; delete/rename hängt an `ADMIN_ROLE_ID` |
| `!l` | geprüft |
| `!j` | geprüft nur, wenn der Bot schon in einem **anderen** Channel sitzt **und dort jemand zuhört** |
| `!p`, `!next`, `!baba` | frei, solange sie nur einreihen; geprüft, wenn ein Radio läuft (die Übernahme beendet den Sender) |
| `!loadq`, `!favs play` | frei – hängen nur an (bei laufendem Radio startet nichts) |
| `!pl play`, `!pl shuffle` | geprüft – ersetzen die Queue und beenden den laufenden Song |
| `!pl queue` | wie `!p`: frei, solange es nur einreiht; geprüft, wenn ein Radio läuft |
| `!pl` (Menü), `!pl save/add/remove/import` | frei – keine Wiedergabe; die Wiedergabe-Buttons des Menüs führen `!pl play/shuffle/queue` als Klicker aus |
| `!pl rename`, `!pl delete` (Befehl und Menü-Button) | keine Wiedergabe; hängen an `ADMIN_ROLE_ID` (`check_admin` bzw. `check_admin_interaction`) |
| `!fav`, `!favs remove`, `!saveq`, `!q` (Blättern/Auswahl), `!lists`, `!text`, `!score`, `!stats`, `!help` | frei – keine Wiedergabe |
| `!help`-Menü | kein eigener Check nötig: führt den Befehl als Klicker durch die normale Pipeline aus |
| `!listen`, `!format`, `!reloadcookies`, `!restart` | eigene Rechte (`ADMIN_ROLE_ID` bzw. Owner) |
| Sprachbefehle (`VoiceListen.handle_text`, auch über `/command` der DM-Bridge) | wie getippt – synthetische Message mit echtem `Member` |
| `/speak` der DM-Bridge | frei – kein Discord-Mitglied, abgesichert über Loopback/`DM_BRIDGE_SECRET` |
| Auto-Leave, Idle-Leave, Move-/Rauswurf-Schutz, Voice-Reparatur, Radio-Reconnect | kein Aufrufer – interne Abläufe |

**Randfälle (entschieden):**

- **Bot in keinem Voice-Channel:** kein Check. `!j`, `!radio`, `!p` holen ihn wie bisher in den Channel des Rufers.
- **`!j`, Bot sitzt woanders und hat Zuhörer:** abgelehnt – niemand von außen nimmt den Zuhörern den Bot weg. Ob
  gerade etwas spielt, ist egal (wie bei allen anderen Checks zählt der Channel, nicht der Wiedergabe-Zustand): auch
  ein stiller Bot gehört den Leuten, die bei ihm sitzen.
- **`!j`, Bot sitzt allein im Channel** (keine Mitglieder außer Bots, `has_listeners()`): erlaubt – es gibt
  niemanden, dem er weggenommen würde, und ohne die Ausnahme käme er bis zum Auto-Leave (5 min) nicht vom Fleck.
- **`!j` aus dem Channel des Bots:** erlaubt (kein Wechsel).
- **`!l` von außerhalb:** abgelehnt, auch wenn der Bot allein oder still ist – streng wie `!stop`/`!clear`; den
  leeren Channel räumt das Auto-Leave.
- **Rufer in gar keinem Voice-Channel:** `!j` meldet wie bisher `error.no_voice`; alles andere wird abgelehnt.
- **`MOVE_GUARD` zusätzlich an:** dessen Owner-only-Absage für `!j`/`!l` kommt zuerst und bleibt unverändert.
- **Sprachbefehle:** laufen durch dieselben Checks. Wer gehört wird, sitzt im Channel und kommt durch. Meldet die
  DM-Bridge einen Sprecher, der nicht beim Musikbot sitzt (DM-Bot hört in einem anderen Channel), gilt dieselbe
  Absage wie getippt.
- **Auto-Leave/Idle-Leave** gehen über `disconnect_voice()` direkt, nicht über `!l` – vom Flag unberührt.

## YouTube Authentication (Cookies)

Cookie config read from `.env` in `config.py` (`YDL_COOKIES_FILE`, `YDL_BROWSER` — beide per Default leer, also keine Cookie-Quelle) and
applied per yt_dlp instance by `Downloader._cookie_opts()`; `update_ydl()` only rebuilds the instances (e.g. after
`!reloadcookies`, so a new `cookies.txt` is read). `cookiefile` takes priority over `cookiesfrombrowser`.
Details → `SETUP.md`.

**Cookielos im Normalbetrieb** (`_cookie_mode = False`): Eine angemeldete YouTube-Session bekommt
Pre-Roll-Werbung, deren Skip-Zeit yt_dlp vor dem ersten Byte abwarten muss (`format["available_at"]`, sonst
CDN-403) — das kostete 5–6 s Startlatenz pro ungecachtem Track. Cookies schaltet erst `enable_cookie_mode()`
zu: automatisch bei Auth-Fehlern (`COOKIE_ERROR_MARKERS` → Alterssperre, Bot-Check, Mitglieder-Video; dann ein
Zweitversuch derselben Abfrage) oder manuell per `!reloadcookies`. Danach bleibt der Modus für den Rest des
Prozesses aktiv und der Metadaten-Cache wird geleert. Alle Extraktionen laufen über
`dl.extract_info_async(query, kind)` → [ADR 0010](../adr/0010-cookielos-zuerst-cookie-fallback.md).
