"""Set the Steam playtime window for today only.

Usage:   python3 steam_playtime_today.py START END
Example: python3 steam_playtime_today.py 11:30 20:00

The settings are in steam_config.json.
"""
from datetime import datetime, timedelta

from steam_common import InputError, calculate_mask, notify, run, text, update_settings


def main(args):
    if len(args) < 2:
        raise InputError(text("today_usage"))

    start, end = args[:2]
    mask = calculate_mask(start, end)
    next_midnight = (datetime.now() + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

    def change(settings):
        settings["temporary_playtime_restrictions"] = {
            "restrictions": {
                "allowed_time_windows": mask,
                "allowed_daily_minutes": 1440
            },
            "rtime_expires": int(next_midnight.timestamp())
        }

    update_settings(change, "title_today")
    notify("title_today", text("today_done", start=start, end=end))


if __name__ == "__main__":
    run(main)
