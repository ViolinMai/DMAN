# DMAN — CLI & Debug Mode Guide

**DMAN CLI** allows you to enqueue downloads, probe links, monitor live transfer progress, and control `aria2c`, AllDebrid, and app settings directly from the terminal. Both the GUI and CLI share the same `aria2c` backend and unified rotating debug log.

---

## 1. Debug Mode (Link & API Diagnostics)

### A) Launch the GUI with live debug tracing:

```bash
python main.py --debug

```

- Prints detailed traces for link parsing, AllDebrid API calls (API keys masked), HTTP `Content-Disposition` headers, and `aria2c` RPC payloads.
- You can also toggle **Debug Trace** at runtime inside the GUI under **Settings → Logs & Debugging**.

### B) Run any CLI command in debug mode:

Pass `--debug` (or `-d`) before or after any subcommand:

```bash
python main.py cli --debug add "https://..."
python main.py cli probe --debug "https://xxx.debrid.it/dl"

```

### C) Tail the live log file (works even while using the GUI):

```bash
python main.py cli logs -n 100        # Show last 100 log lines
python main.py cli logs --follow      # Stream live logs (like tail -f)

```

---

## 2. Probing Links Before Downloading (`probe`)

Inspect how DMAN classifies a URL, check HTTP redirects, `Content-Disposition` filenames, file sizes, and AllDebrid support **without starting a download**:

```bash
python main.py cli probe "https://xxx.debrid.it/dl" --debug
python main.py cli probe "https://host.com/file.zip" --json

```

---

## 3. Adding Downloads (`add`)

```bash
# Direct URL, AllDebrid link, Magnet URI, or local .torrent file
python main.py cli add "https://example.com/file.mkv"

# Multiple links with custom folder, subfolder, and live terminal monitor
python main.py cli add "LINK1" "LINK2" --dir "/mnt/storage/Videos" --subfolder "Season01" --watch

# Force AllDebrid unrestricting on or off
python main.py cli add "https://host.com/file.rar" --alldebrid
python main.py cli add "https://example.com/file.iso" --no-alldebrid

# Set custom output filename and queue priority
python main.py cli add "https://..." -o "movie.mkv" --priority high

```

---

## 4. Monitoring & Inspection (`status` / `list` / `watch` / `inspect`)

```bash
# System health (aria2c RPC, free disk space, AllDebrid account, log path)
python main.py cli status
python main.py cli status --json

# List tasks (all | active | waiting | paused | complete | error)
python main.py cli list
python main.py cli list --filter active
python main.py cli list --filter error

# Live terminal dashboard (progress bar, speed, ETA)
python main.py cli watch
python main.py cli watch --interval 0.5 --all

# Inspect full details & error codes for a specific GID
python main.py cli inspect <GID>

```

---

## 5. Task Queue Controls (`pause` / `resume` / `retry` / `remove` / `priority` / `move`)

```bash
python main.py cli pause <GID>
python main.py cli resume <GID>
python main.py cli retry <GID>                 # Re-queue failed/stopped task
python main.py cli remove <GID>
python main.py cli pause-all
python main.py cli resume-all
python main.py cli purge                       # Clear completed/error/removed tasks from aria2c

python main.py cli priority <GID> high         # high | normal | low
python main.py cli move <GID> "/new/folder"    # Change destination directory

```

---

## 6. Configuration, AllDebrid & Daemon Management

```bash
# View or update settings (applied live to aria2c)
python main.py cli config show
python main.py cli config set max_overall_download_limit_mb 10
python main.py cli config set debug_mode true
python main.py cli config set default_download_dir "/mnt/storage/Downloads"

# Test AllDebrid account status or unlock a single link
python main.py cli alldebrid info
python main.py cli alldebrid unlock "https://host.com/file.zip"

# Control background aria2c daemon
python main.py cli daemon start
python main.py cli daemon restart
python main.py cli daemon stop

```

---

## 7. `.desktop` Launcher & Shell Alias

### Shell Alias (Bash / Zsh)

Add this line to `~/.bashrc` or `~/.zshrc` to run commands with `dman` from anywhere:

```bash
alias dman='python /path/to/DMAN/main.py cli'

```

Example usage: `dman status`, `dman watch`, `dman probe --debug "URL"`.

### Linux `.desktop` Entry Example (`~/.local/share/applications/dman.desktop`)

```ini
[Desktop Entry]
Type=Application
Name=DMAN Download Manager
Comment=aria2c & AllDebrid Download Manager
Exec=python /path/to/DMAN/main.py --debug
Icon=/path/to/DMAN/app_icon.png
Terminal=false
Categories=Network;FileTransfer;

```

_(Remove `--debug` from `Exec` if you only want standard logging; `Terminal=false` keeps the GUI clean while still writing logs to `~/.config/dman/dman_debug.log`.)_
