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

Drag the edge of any column header to resize it. Each drag moves width between
the two columns on either side of the handle. The Name column takes the
leftover space on load and when the window resizes. If the window is too
narrow for the current widths, the table scrolls sideways as one piece,
header included. Widths are saved in the browser's local storage for the next
visit.

## How it reads the phone

- `du` walk of `/storage/emulated/0` for every file and directory
- `dumpsys diskstats` for per-app data, APK and cache sizes
- `df -k /data` for capacity

Nothing is written to the phone. Shared storage is read directly; the rest of
`/data` needs root, so on a normal device it appears as one Unaccounted row.
The dumps stay in a temporary directory and are deleted when the script exits.
