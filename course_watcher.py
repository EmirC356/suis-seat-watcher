"""Sabanci SUIS seat watcher.

Checks the public "Detailed Class Information" page for each CRN and notifies
you when Actual < Capacity (a seat opened). Standard library only.

    python course_watcher.py --once     # one check, then exit (what the scheduled task runs)
    python course_watcher.py            # loop forever in a terminal
    python course_watcher.py --test     # send a test notification and exit
"""
import json
import os
import random
import re
import smtplib
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
STATE_PATH = HERE / "state.json"
LOG_PATH = HERE / "watcher.log"
URL = "https://suis.sabanciuniv.edu/prod/bwckschd.p_disp_detail_sched?term_in={term}&crn_in={crn}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) course-seat-watcher"
HARD_LIMIT_SECONDS = 150   # a single check that takes longer than this is killed
FAIL_ALERT_AFTER = 10      # consecutive failed checks before a "watcher can't reach SUIS" alert

socket.setdefaulttimeout(20)


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass  # no console under pythonw
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > 2_000_000:
            LOG_PATH.replace(LOG_PATH.with_suffix(".old.log"))
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_state():
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"last_alert": {}, "fails": 0, "fail_alerted": False}


def save_state(state):
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(STATE_PATH)


def http(url, data=None, headers=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_seats(term, crn):
    html = http(URL.format(term=term, crn=crn))
    title = re.search(r'<th CLASS="ddlabel" scope="row" >(.*?)<br', html, re.S | re.I)
    title = re.sub(r"<[^>]+>|&nbsp;|\[ Syllabus \]", " ", title.group(1)) if title else f"CRN {crn}"
    title = " ".join(title.split())
    row = re.search(
        r"Seats</SPAN></th>\s*<td[^>]*>\s*(-?\d+)\s*</td>\s*<td[^>]*>\s*(-?\d+)\s*</td>\s*<td[^>]*>\s*(-?\d+)",
        html, re.S | re.I)
    if not row:
        raise ValueError("could not find the Seats row (page layout changed or bad CRN/term)")
    cap, actual, remaining = map(int, row.groups())
    return title, cap, actual, remaining


# ---------- notifiers ----------

def notify_ntfy(cfg, subject, body, url):
    http(f"https://ntfy.sh/{cfg['topic']}", data=body.encode(), headers={
        "Title": subject.encode("ascii", "ignore").decode(),
        "Priority": "urgent", "Tags": "rotating_light", "Click": url,
    })


def notify_telegram(cfg, subject, body, url):
    data = urllib.parse.urlencode({"chat_id": cfg["chat_id"], "text": f"{subject}\n\n{body}\n{url}"}).encode()
    http(f"https://api.telegram.org/bot{cfg['bot_token']}/sendMessage", data=data)


def notify_whatsapp(cfg, subject, body, url):
    # CallMeBot free WhatsApp API: https://www.callmebot.com/blog/free-api-whatsapp-messages/
    q = urllib.parse.urlencode({"phone": cfg["phone"], "apikey": cfg["apikey"], "text": f"{subject}\n{body}\n{url}"})
    http(f"https://api.callmebot.com/whatsapp.php?{q}")


def notify_email(cfg, subject, body, url):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg["username"], cfg["to"]
    msg.set_content(f"{body}\n\n{url}")
    with smtplib.SMTP_SSL(cfg.get("smtp_host", "smtp.gmail.com"), cfg.get("smtp_port", 465), timeout=20) as s:
        s.login(cfg["username"], cfg["app_password"])
        s.send_message(msg)


NOTIFIERS = {"ntfy": notify_ntfy, "telegram": notify_telegram, "whatsapp": notify_whatsapp, "email": notify_email}


def notify(config, subject, body, url):
    sent = 0
    for name, fn in NOTIFIERS.items():
        cfg = config.get(name) or {}
        if not cfg.get("enabled"):
            continue
        try:
            fn(cfg, subject, body, url)
            sent += 1
            log(f"  -> sent via {name}")
        except Exception as e:
            log(f"  !! {name} failed: {e}")
    if not sent:
        log("  !! no notifier succeeded - check config.json")


# ---------- main ----------

def check_all(config, state):
    term, crns = str(config["term"]), [str(c) for c in config["crns"]]
    repeat = int(config.get("repeat_while_open_minutes", 5)) * 60
    ok = 0
    for crn in crns:
        url = URL.format(term=term, crn=crn)
        try:
            title, cap, actual, rem = fetch_seats(term, crn)
            ok += 1
        except Exception as e:
            log(f"{crn}: fetch failed: {e}")
            continue
        is_open = actual < cap
        log(f"{crn} {title}: {actual}/{cap} (remaining {rem}){'  <<< OPEN' if is_open else ''}")
        last = state["last_alert"].get(crn)
        if is_open:
            if last is None or time.time() - last >= repeat:
                notify(config, f"SEAT OPEN: {title}",
                       f"{title}\nActual {actual} / Capacity {cap} - {cap - actual} seat(s) free. Register now!", url)
                state["last_alert"][crn] = time.time()
        elif last is not None:
            del state["last_alert"][crn]
            log(f"{crn}: full again")

    if ok:
        if state.get("fail_alerted"):
            notify(config, "Course watcher recovered", "SUIS is reachable again; watching resumed.", URL.format(term=term, crn=crns[0]))
        state["fails"], state["fail_alerted"] = 0, False
    else:
        state["fails"] = state.get("fails", 0) + 1
        if state["fails"] >= FAIL_ALERT_AFTER and not state.get("fail_alerted"):
            notify(config, "Course watcher can't reach SUIS",
                   f"{state['fails']} checks in a row failed. Check your internet / watcher.log.", URL.format(term=term, crn=crns[0]))
            state["fail_alerted"] = True


def main():
    if not CONFIG_PATH.exists():
        sys.exit("config.json not found. Copy config.example.json to config.json and fill in your term, CRNs and a notifier.")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    if "--test" in sys.argv:
        term, crn = str(config["term"]), str(config["crns"][0])
        notify(config, "Course watcher test", "If you see this, notifications work.", URL.format(term=term, crn=crn))
        return

    if "--once" in sys.argv:
        # Watchdog: never let a single run hang, whatever the network does.
        threading.Timer(HARD_LIMIT_SECONDS, lambda: (log("run exceeded time limit, killed"), os._exit(2))).start()
        state = load_state()
        check_all(config, state)
        save_state(state)
        os._exit(0)

    interval = max(30, int(config.get("interval_seconds", 60)))
    log(f"Watching {', '.join(map(str, config['crns']))} every ~{interval}s (terminal mode)")
    while True:
        state = load_state()
        check_all(config, state)
        save_state(state)
        time.sleep(interval + random.uniform(0, 10))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
