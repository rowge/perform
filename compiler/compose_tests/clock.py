import os
import signal
import subprocess
import tempfile
from pathlib import Path

from .common import ROOT, compile_one, expect, write_listing


def _clock_stamp(moment):
    return f"{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"


def _clock_line(kind, moment):
    stamp = _clock_stamp(moment)
    if kind == "week":
        names = (
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday",
        )
        return f"every {names[moment.weekday()]} at {stamp}"
    return f"every day at {stamp}"


def _clock_listing(schedule, zone):
    zone_line = f'  "{zone}"\n' if zone else ""
    return (
        "clock\n"
        f"  {schedule}\n"
        f"{zone_line}"
        "  hand back a result\n"
        '    "tick"\n'
    )


def _prove_clock_tick(folder, name, zone_name, kind):
    """One tick, then the process is still running.

    The child zone is Pacific/Auckland. A day or a weekday with no zone
    line is UTC, so that zone must not be the one that fires. A named
    zone uses that name's civil time.
    """
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    lead = 12
    if zone_name is None:
        moment = datetime.now(timezone.utc) + timedelta(seconds=lead)
    else:
        moment = datetime.now(ZoneInfo(zone_name)) + timedelta(seconds=lead)
    schedule = _clock_line(kind, moment)
    path = write_listing(folder, name, _clock_listing(schedule, zone_name))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile", schedule)
        if built is not None:
            err = built.stderr.decode()[-400:]
            out = built.stdout.decode()[-400:]
            if out:
                print(out)
            if err:
                print(err)
        return 1
    env = os.environ.copy()
    env["TZ"] = "Pacific/Auckland"
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=20)
        print("FAIL", name, "exited", proc.returncode, out, err, schedule)
        return 1
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
    ok = out == b"tick\n" and err == b""
    print(("ok " if ok else "FAIL "), name, out, err, schedule)
    return 0 if ok else 1


def prove_clock_dst():
    """A tick across a daylight-saving change keeps the written local time.

    now is fixed, so the test does not wait. Spring-forward is
    2027-03-13 12:00 in America/New_York, and the next 07:00 is
    2027-03-14. Fall-back is 2027-11-06 12:00, and the next 07:00 is
    2027-11-07. A Sunday clock uses those same mornings. A June morning
    has no change, so the offset at the tick matches the offset now.
    The repeated fall hour is every day at 01:30 from that same
    Saturday noon. It fires once, at 01:30 EDT, which is 05:30Z, and
    not at the later 01:30 EST (06:30Z). A read at that first tick
    moves to 01:30 on 2027-11-08. A written 02:30 on the spring-forward
    day does not exist. It fires once at 03:30 EDT (07:30Z), from a
    start the day before, from 01:45 EST, and from 03:15 EDT. A read at
    03:30 EDT moves to 02:30 the next day. A Sunday clock does the same.
    """
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    ny = ZoneInfo("America/New_York")
    gap = datetime(2027, 3, 14, 3, 30, tzinfo=ny)
    # name, now, weekday, hour, minute, first, expect
    cases = (
        ("spring-day", datetime(2027, 3, 13, 12, 0, tzinfo=ny), -1, 7, 0, 1,
         datetime(2027, 3, 14, 7, 0, tzinfo=ny)),
        ("spring-week", datetime(2027, 3, 13, 12, 0, tzinfo=ny), 0, 7, 0, 1,
         datetime(2027, 3, 14, 7, 0, tzinfo=ny)),
        ("fall-day", datetime(2027, 11, 6, 12, 0, tzinfo=ny), -1, 7, 0, 1,
         datetime(2027, 11, 7, 7, 0, tzinfo=ny)),
        ("fall-week", datetime(2027, 11, 6, 12, 0, tzinfo=ny), 0, 7, 0, 1,
         datetime(2027, 11, 7, 7, 0, tzinfo=ny)),
        ("june-day", datetime(2027, 6, 15, 12, 0, tzinfo=ny), -1, 7, 0, 1,
         datetime(2027, 6, 16, 7, 0, tzinfo=ny)),
        ("fall-repeat", datetime(2027, 11, 6, 12, 0, tzinfo=ny), -1, 1, 30, 1,
         datetime(2027, 11, 7, 5, 30, tzinfo=timezone.utc)),
        ("fall-repeat-next", datetime(2027, 11, 7, 5, 30, tzinfo=timezone.utc),
         -1, 1, 30, 0, datetime(2027, 11, 8, 1, 30, tzinfo=ny)),
        ("spring-gap-noon", datetime(2027, 3, 13, 12, 0, tzinfo=ny), -1, 2, 30, 1,
         gap),
        ("spring-gap-before", datetime(2027, 3, 14, 1, 45, tzinfo=ny), -1, 2, 30, 1,
         gap),
        ("spring-gap-after", datetime(2027, 3, 14, 3, 15, tzinfo=ny), -1, 2, 30, 1,
         gap),
        ("spring-gap-next", datetime(2027, 3, 14, 3, 30, tzinfo=ny), -1, 2, 30, 0,
         datetime(2027, 3, 15, 2, 30, tzinfo=ny)),
        ("spring-gap-week", datetime(2027, 3, 13, 12, 0, tzinfo=ny), 0, 2, 30, 1,
         gap),
    )
    companion = ROOT / "compiler" / "companion.c"
    with tempfile.TemporaryDirectory(prefix="perform-clock-dst-") as raw:
        folder = Path(raw)
        source = folder / "clock-dst-probe.c"
        source.write_text(
            "#define _GNU_SOURCE\n"
            "#include <stdio.h>\n"
            "#include <stdlib.h>\n"
            f"#include \"{companion}\"\n"
            "int main(int argc, char **argv) {\n"
            "    time_t now;\n"
            "    time_t tick = 0;\n"
            "    int rc;\n"
            "    if (argc != 8)\n"
            "        return 2;\n"
            "    now = (time_t)strtoll(argv[1], NULL, 10);\n"
            "    rc = next_clock_time(\n"
            "        now, 0, atoi(argv[7]), argv[2],\n"
            "        atoi(argv[3]), atoi(argv[4]), atoi(argv[5]),\n"
            "        atoi(argv[6]), &tick\n"
            "    );\n"
            "    if (rc != 0)\n"
            "        return 1;\n"
            "    printf(\"%lld\\n\", (long long)tick);\n"
            "    return 0;\n"
            "}\n",
            encoding="utf-8",
        )
        binary = folder / "clock-dst-probe"
        built = subprocess.run(
            ["clang", "-o", str(binary), str(source)],
            capture_output=True,
            timeout=120,
        )
        if built.returncode != 0:
            print("FAIL clock-dst compile")
            err = built.stderr.decode()[-400:]
            if err:
                print(err)
            return 1
        fails = 0
        for name, now, weekday, hour, minute, first, expect in cases:
            ran = subprocess.run(
                [
                    str(binary),
                    str(int(now.timestamp())),
                    "America/New_York",
                    str(hour), str(minute), "0",
                    str(weekday),
                    str(first),
                ],
                capture_output=True,
                timeout=5,
            )
            got = ran.stdout.decode().strip()
            want = str(int(expect.timestamp()))
            ok = ran.returncode == 0 and got == want and ran.stderr == b""
            print(
                ("ok " if ok else "FAIL "),
                "clock-dst",
                name,
                got,
                want,
                ran.returncode,
            )
            if not ok:
                fails += 1
        return fails


def prove_clocks(folder):
    """A day, a weekday, UTC, a named zone, a bad zone, and a block.

    D352. No zone line is UTC even when the machine zone is somewhere
    else. D219. A bad zone writes the zone line. A block contains that
    failure, and so does a retry. The earlier try stays quiet.
    """
    fails = 0
    fails += prove_clock_dst()
    fails += _prove_clock_tick(folder, "clock-day", None, "day")
    fails += _prove_clock_tick(folder, "clock-week", None, "week")
    fails += _prove_clock_tick(folder, "clock-zone", "America/New_York", "day")
    zone_line = b"clock could not read the zone Not/AZone\n"
    fails += expect(
        folder, "clock-bad-zone",
        """clock
  every 1 second
  "Not/AZone"
  hand back a result
    "tick"
""",
        b"", zone_line, 1,
    )
    fails += expect(
        folder, "clock-zone-block",
        """do several in order and stop at the first failure
  clock
    every 1 second
    "Not/AZone"
    hand back a result
      "inside"
  hand back a result
    "inside"
hand back a result
  "after"
""",
        b"after\n", zone_line, 1,
    )
    fails += expect(
        folder, "clock-zone-retry",
        """retry a step
  clock
    every 1 second
    "Not/AZone"
    hand back a result
      "inside"
hand back a result
  "after"
""",
        b"after\n", zone_line, 1,
    )
    return fails


def ticks(folder):
        fails = 0
        fails += prove_clocks(folder)
        return fails
