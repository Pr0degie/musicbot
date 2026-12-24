# 🎵 Discord Music Bot

Modular Discord music bot powered by yt_dlp, FFmpeg, buttons and equalizer presets.  
Built with [discord.py](https://discordpy.readthedocs.io/en/stable/) and [yt_dlp](https://github.com/yt-dlp/yt-dlp).

---

## Features

- Play YouTube links, playlists and search terms
- Control buttons directly in Discord: ⏮️ ⏸️/▶️ ⏭️ 🔁 🔂 ❌ ⭐ (shared favorites); ⏮️ goes back several songs
- Autoplay: finds the next song automatically when queue runs out
- Equalizer presets: `bassboost`, `flat`, `vocalboost`, `superbass`, `punchy`, `nightcore`, `karaoke`, `8d`
- Audio format: `webm` (default — YouTube's Opus audio, no conversion on download) or `mp3`
- Internet radio via direct stream
- Queue management with save/load, shuffle and loop mode
- Playlists: save, edit and play them via `!pl` — with a button menu, YouTube playlist import and the shared favorites
- Fast start: new songs play after ~3 s (playback begins while downloading); short songs are cached, long songs (>20 min) are streamed
- Auto-leave: bot leaves voice when all users go, or after 2 h of inactivity
- Voice stability: reconnect watchdog recovers playback after Discord drops (code 1006); after a network outage the bot rebuilds the voice connection itself and posts a note in chat
- Move guard (optional): only the owner may move or kick the bot, anyone else's move or kick gets undone
- Voice control (German: "yo bot, spiel …") — optional, off by default (`VOICE_CONTROL`, for the bot's own listening also `VOICE_OWN_LISTEN`); once enabled the bot listens on its own in the voice channel, wake word via `VOICE_WAKE_WORDS`

---

## Commands (prefix: `!`)

**Playback**

| Command | Description |
|---|---|
| `!p <url/search>` | Play music — YouTube URL, playlist or title search (in the bot channel the link alone is enough, see `LINK_CHANNEL_ID`) |
| `!next <url/search>` | Queue a song as next |
| `!s` | Skip |
| `!x` | Pause |
| `!resume` | Resume |
| `!now <url/search/n>` | Play immediately, skip current song — also accepts queue position `n` |
| `!seek <time>` | Jump to position — e.g. `1:23` or `83` |
| `!replay` | Re-queue last song |

**Queue**

| Command | Description |
|---|---|
| `!q` | Show queue (paginated), remove or move a song via select menu |
| `!shuffle` | Shuffle queue |
| `!clear` | Stop + clear queue (undo for 30 s) |
| `!remove <n>` | Remove song at position `n` |
| `!move <n\|title>` | Move song to front — by position or title search |
| `!loop` | Loop mode: off → song → queue → off |
| `!saveq <name>` | Save current queue |
| `!loadq <name>` | Load saved queue |
| `!loadq last` | Load the queue of the last session |
| `!lists` | List all saved queues |
| `!pl` (`!playlist`) | Playlist menu with buttons: pick a playlist, then play, queue, shuffle, add/remove tracks, rename, delete; save the queue or import a YouTube playlist. Favorites and the last session are listed too |
| `!pl <name>` | Open a playlist directly |
| `!pl play\|shuffle\|queue <name>` | Play now (replaces the queue), play shuffled, or append to the queue |
| `!pl save <name>` · `!pl add <name> [url/search]` · `!pl remove <name> <no>` | Save the queue · add the current song (or a URL/search hit) · remove a track |
| `!pl rename <old> <new>` · `!pl delete <name>` · `!pl import <playlist-url> [name]` | Rename/delete (admin role if set) · store a YouTube playlist without playing it |

**Audio & Radio**

| Command | Description |
|---|---|
| `!eq <preset>` | Set EQ preset (no argument: list all) |
| `!format <type>` | Switch audio format: `mp3` or `webm` |
| `!radio` | Show station list |
| `!radio <nr/name>` | Play station |
| `!radio <url> [name]` | Play & save stream (once it has run for a few seconds) |
| `!radio delete <nr/name>` | Delete station |
| `!radio rename <nr/name> <new name>` | Rename station |
| `!stop` | Stop playback/radio (queue is preserved) |

**Misc**

| Command | Description |
|---|---|
| `!score` | Top 10 most played songs |
| `!fav` | Add/remove the current song to/from the shared favorites (also ⭐ on the card) |
| `!favs` | Show favorites · `!favs play` queues all · `!favs remove <n>` |
| `!baba` | Play the playlist from `BABA_PLAYLIST_URL` (`.env`) |
| `!text` | Fetch song lyrics |
| `!stats` | Bot stats (RAM, CPU, cache) |
| `!help` / `!h` | Command overview (paginated) |
| `!j` / `!l` | Join / leave voice channel |
| `!dm` | Show DM-bridge status (AI dungeon master audio output) |
| `!reloadcookies` | Reload `cookies.txt` without restarting |
| `!listen on\|off` | Voice control on/off, also via the 🎙️ button (requires `VOICE_CONTROL=true`) |
| `!debug on\|off` | Terminal output: full diagnostics or essentials only (`bot.log` is always complete, except for the routine `packets were lost` lines) |
| `!restart` | Restart bot (owner only) — new (minimized) console window on Windows, in-place on Linux |

---

## Project Structure

```
├── main.py                    # Entry point
├── config.py                  # Load environment variables
├── cogs/
│   ├── music.py               # Core: queue, EQ, autoplay, !text, !format
│   ├── music_playback.py      # PlaybackMixin: play_next, FFmpeg sources, Now Playing card
│   ├── music_track_end.py     # TrackEndMixin: track end (resume, stream retry, loop, next track)
│   ├── music_enqueue.py       # EnqueueMixin: search/URL flow of !p, !next, !now
│   ├── music_dm_resume.py     # DmResumeMixin: resumes music after DM-Bridge speech
│   ├── music_prefetch.py      # PrefetchMixin: kicks prefetch of upcoming songs
│   ├── music_voice_ui.py      # Join/leave/idle, watchdog, voice repair, progress bar
│   ├── music_voice_guard.py   # VoiceGuardMixin: move/kick guard (MOVE_GUARD)
│   ├── music_radio.py         # RadioMixin: internet radio (!radio)
│   ├── music_stats.py         # StatsMixin: !score, !stats
│   ├── music_queue_io.py      # QueuePersistenceMixin: !saveq, !loadq, !lists
│   ├── music_favorites.py     # FavoritesMixin: !fav, !favs, ⭐ (data/favorites.json)
│   ├── music_playlists.py     # PlaylistMixin: !playlist / !pl (manage and play saved playlists)
│   ├── downloader.py          # Downloader: resolve_track phases (file, progressive download or stream)
│   ├── downloader_ydl.py      # yt_dlp instances (fast YouTube client), cookie mode, extraction
│   ├── downloader_cache.py    # Metadata cache (data/metadata_cache.json)
│   ├── downloader_prefetch.py # Prefetch of the next queue/autoplay song
│   ├── downloader_cleanup.py  # data/downloads/ cleanup (DOWNLOADS_MAX_MB)
│   ├── downloader_progressive.py # Progressive download (playback starts while downloading)
│   ├── presets.py             # EQ filter chains
│   ├── basic.py               # !j, !l, !ping, !echo, !help, !debug, !restart
│   ├── dm_bridge.py           # HTTP audio-output bridge for AI dungeon master (localhost path + remote byte mode)
│   ├── voice_listen.py        # Voice control (!listen)
│   └── voice_sink.py          # Audio receive for own listening (voice_recv)
├── views/
│   ├── music_controls.py      # Now-playing card + buttons (Back, Pause/Resume, Skip, Autoplay, Loop, Clear, Favorite, Listen)
│   ├── queue_view.py          # Paginated queue view
│   ├── playlist_view.py       # Playlist menu (!pl): overview + detail with buttons
│   ├── listen_view.py         # Listen button on the !listen message
│   └── help_view.py           # Paginated !help
├── utils/                     # logger (console + logs/bot.log), paths (data/, logs/), files.safe_unlink, i18n.t, voice, text, ffmpeg, checks, …
├── tools/
│   ├── logsummary.py          # Timeline of the last run from logs/bot.log
│   └── multi_bots.py          # Run several bot instances in parallel (docs/multi-bots.md)
├── locales/
│   ├── en.json                # English strings
│   └── de.json                # German strings
├── data/                      # Runtime data, created by the bot (not in git)
│   ├── downloads/             # Audio cache
│   ├── playlists/             # Saved queues / playlists (!saveq, !loadq, !pl)
│   ├── online_messages.txt    # Optional: your own lines for the online message (one per line)
│   └── *.json                 # last_queue, metadata_cache, play_counts, favorites
├── logs/                      # bot.log (current run) + bot.log.1 … .10 (previous runs)
└── tests/                     # pytest suite
```

---

## Language

Set via `LANGUAGE` in `.env`:

```env
LANGUAGE=en   # English (default)
LANGUAGE=de   # German
```

---

## Setup

→ See [`SETUP.md`](SETUP.md)
