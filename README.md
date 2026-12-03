# SUIS Seat Watcher

Get a phone notification the moment a seat opens in a full Sabancı University course.

The script checks the public SUIS "Detailed Class Information" page for each CRN you list. When `Actual < Capacity`, it alerts you through ntfy, Telegram, WhatsApp or email, and keeps reminding you every few minutes while the seat stays open. It needs Python 3.8+ and nothing else: standard library only, no `pip install`.

## Setup

1. Copy `config.example.json` to `config.json`.
2. Set `term` and `crns`. Both are in the SUIS URL of the course's detail page (`term_in=...` and `crn_in=...`). You can watch several CRNs at once.
3. Turn on at least one notifier (see below).
4. Run `python course_watcher.py --test` to check that the notification reaches your phone.

## Running it

```
python course_watcher.py            # keep checking in a terminal (every interval_seconds, min 30)
python course_watcher.py --once     # check once and exit (for a scheduler)
python course_watcher.py --test     # send a test notification and exit
```

To run it in the background on Windows, create a Task Scheduler task that runs `pythonw.exe course_watcher.py --once` every minute. A single run is killed after 150 seconds, so a hung network request can't pile up runs. If 10 checks in a row fail, you get a "can't reach SUIS" alert, and another one when it recovers.

Output goes to `watcher.log` next to the script (rotated at 2 MB). Alert state is kept in `state.json`.

## Notifiers

| Notifier | What to fill in |
|---|---|
| **ntfy** (easiest) | Install the [ntfy](https://ntfy.sh) app and subscribe to a topic. Anyone who knows the topic name can read and send to it, so make it long and random. |
| **Telegram** | Create a bot with @BotFather for `bot_token`, then put your own `chat_id`. |
| **WhatsApp** | Uses the free [CallMeBot](https://www.callmebot.com/blog/free-api-whatsapp-messages/) API: get an `apikey` from them for your number. |
| **Email** | Gmail address plus an [app password](https://myaccount.google.com/apppasswords) (not your normal password). `smtp_host` / `smtp_port` can be overridden. |

`config.json` holds your tokens, so it's in `.gitignore`. Keep it out of any repo.

## Be nice to SUIS

Keep `interval_seconds` at 60 or above. One request per CRN per minute is plenty to catch a seat; hammering the registration server helps nobody.

This is a personal project and is not affiliated with Sabancı University. If SUIS changes its page layout, the parser will report `could not find the Seats row`. Open an issue if that happens.

## License

GPL-3.0. See [LICENSE](LICENSE).
