"""Set the weekly Steam playtime schedule. Days that are not listed are blocked.

Usage:   python3 steam_playtime_week.py DAYS START END [DAYS START END ...]
Example: python3 steam_playtime_week.py Sun-Thu 09:00 20:30 Fri-Sat 09:00 22:30

The settings are in steam_config.json.
"""
from steam_common import InputError, calculate_mask, notify, run, text, update_settings

# Weekday numbers of Steam. Only the first two letters count, in English or German.
WEEKDAYS = {
    "su": 0, "so": 0,
    "mo": 1,
    "tu": 2, "di": 2,
    "we": 3, "mi": 3,
    "th": 4, "do": 4,
    "fr": 5,
    "sa": 6,
}


def parse_days(days):
    """Turn 'Sun-Thu', 'So-Do' or 'Mon,Wed' into a set of Steam weekday numbers."""
    result = set()
    for part in days.split(","):
        try:
            numbers = [WEEKDAYS[day.strip().lower()[:2]] for day in part.split("-", 1)]
        except KeyError:
            raise InputError(text("week_unknown_day", day=part)) from None
        first, last = numbers[0], numbers[-1]
        result.update((first + i) % 7 for i in range((last - first) % 7 + 1))
    return result


def main(args):
    args = [arg.replace(";", "") for arg in args]
    args = [arg for arg in args if arg]
    if not args or len(args) % 3 != 0:
        raise InputError(text("week_usage"))

    rules = [args[i:i + 3] for i in range(0, len(args), 3)]
    week = [{"allowed_time_windows": "0", "allowed_daily_minutes": 1440} for _ in range(7)]
    for days, start, end in rules:
        mask = calculate_mask(start, end)
        for day in parse_days(days):
            week[day]["allowed_time_windows"] = mask

    def change(settings):
        restrictions = settings.setdefault("playtime_restrictions", {})
        restrictions["apply_playtime_restrictions"] = True
        restrictions["playtime_days"] = week

    update_settings(change, "title_week")
    notify("title_week", text(
        "week_done",
        rules="\n".join(f"• {days}: {start} - {end}" for days, start, end in rules)
    ))


if __name__ == "__main__":
    run(main)
