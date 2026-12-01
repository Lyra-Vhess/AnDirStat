# AnDirStat

Shows where an Android phone's storage went, as one self-contained HTML page
with a collapsible tree, WinDirStat style.

## Requirements

- `adb` on PATH, with the device authorized
- Python 3.7 or newer

## Usage

    ./build.py                # Linux: the only connected device
    python build.py           # Windows, same thing
    python build.py 31091JEHN05022   # a specific serial, or host:port for wireless adb

The page is written to `index.html` next to the script. Open that file in any
browser.

## Friendly names

App rows show a friendly name when the package is listed in `labels.json`,
with the raw package name underneath. Add entries there for anything showing
up as a bare package name. Keys are package names, the same on every phone.
A missing or invalid `labels.json` just means raw names.

## Column widths

Drag the edge of any column header to resize it. The last four columns keep
their pixel widths and the Name column takes the rest. Widths are saved in the
browser's local storage for the next visit.

## How it reads the phone

- `du` walk of `/storage/emulated/0` for every file and directory
- `dumpsys diskstats` for per-app data, APK and cache sizes
- `df -k /data` for capacity

Nothing is written to the phone. Shared storage is read directly; the rest of
`/data` needs root, so on a normal device it appears as one Unaccounted row.
The dumps stay in a temporary directory and are deleted when the script exits.

The script sets `ADB_BURST_MODE=1` on its adb calls, which speeds up transfers
on adb 36 or newer. adb reads that variable only when it starts its server, so
a server that is already running keeps its old setting. Run `adb kill-server`
before the script if you want burst mode switched on.
