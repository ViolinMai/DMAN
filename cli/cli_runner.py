import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from backend.alldebrid_api import AllDebridClient, AllDebridError
from backend.aria2_rpc import Aria2RPCClient
from core.config import AppConfig
from core.formatters import format_bytes, format_eta, format_speed, resolve_display_name, resolve_source_uri
from core.link_parser import extract_smart_links
from core.settings import SettingsManager
from core.system_integration import SystemIntegration


class DMANCli:
    def __init__(self, debug: bool = False, verbose: bool = False) -> None:
        self.logger = logging.getLogger("DMAN.CLI")
        self.settings = SettingsManager()
        self.rpc_client = Aria2RPCClient(self.settings)
        self.ad_client = AllDebridClient(self.settings.get("alldebrid_api_key", ""))
        self.debug = debug
        self.verbose = verbose

    def ensure_backend(self) -> bool:
        self.logger.debug("Pinging aria2c JSON-RPC daemon on %s...", self.rpc_client.rpc_url)
        if not self.rpc_client.ensure_daemon_running():
            self.logger.error("Could not reach or spawn aria2c daemon. Ensure 'aria2c' is installed in PATH.")
            return False
        self.logger.debug("aria2c daemon is active and responsive.")
        return True

    # ------------------------------------------------------------------
    # 1. SYSTEM STATUS & DAEMON CONTROL
    # ------------------------------------------------------------------
    def cmd_status(self, as_json: bool = False) -> int:
        rpc_ok = self.rpc_client.ensure_daemon_running()
        version = "Offline"
        global_stat: Dict[str, Any] = {}
        if rpc_ok:
            try:
                ver_res = self.rpc_client.call("aria2.getVersion") or {}
                version = ver_res.get("version", "Unknown")
                global_stat = self.rpc_client.call("aria2.getGlobalStat") or {}
            except Exception as exc:
                self.logger.debug("aria2 status query failed: %s", exc)

        default_dir = self.settings.get("default_download_dir", AppConfig.get_default_download_dir())
        free_bytes = SystemIntegration.get_disk_free_bytes(default_dir)

        ad_status = "Disabled"
        ad_user = None
        if self.settings.get("alldebrid_enabled", False) and self.ad_client.api_key:
            try:
                user = self.ad_client.get_user_info(force_refresh=True)
                tier = "Premium" if user.get("isPremium") else ("Trial" if user.get("isTrial") else "Free")
                ad_status = f"Connected ({user.get('username')}, {tier})"
                ad_user = user
            except AllDebridError as exc:
                ad_status = f"Auth Error: [{exc.code}] {exc.message}"

        payload = {
            "app_version": AppConfig.APP_VERSION,
            "aria2_rpc_online": rpc_ok,
            "aria2_version": version,
            "rpc_url": self.rpc_client.rpc_url,
            "active_tasks": int(global_stat.get("numActive", 0)),
            "waiting_tasks": int(global_stat.get("numWaiting", 0)),
            "stopped_tasks": int(global_stat.get("numStopped", 0)),
            "global_speed_bps": int(global_stat.get("downloadSpeed", 0)),
            "global_speed_human": format_speed(int(global_stat.get("downloadSpeed", 0))),
            "default_download_dir": default_dir,
            "disk_free_bytes": free_bytes,
            "disk_free_human": format_bytes(free_bytes),
            "alldebrid_status": ad_status,
            "alldebrid_user": ad_user,
            "log_file": str(AppConfig.get_log_file()),
        }

        if as_json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0

        print(f"=== DMAN v{AppConfig.APP_VERSION} System Status ===")
        print(f"aria2c RPC:         {'ONLINE' if rpc_ok else 'OFFLINE'} (v{version}) [{self.rpc_client.rpc_url}]")
        print(
            f"Queue:              Active: {payload['active_tasks']} | "
            f"Waiting: {payload['waiting_tasks']} | Stopped: {payload['stopped_tasks']} | "
            f"Speed: {payload['global_speed_human']}"
        )
        print(f"Download Directory: {default_dir}")
        print(f"Free Disk Space:    {format_bytes(free_bytes)}")
        print(f"AllDebrid Status:   {ad_status}")
        print(f"Debug Log File:     {AppConfig.get_log_file()}")
        return 0 if rpc_ok else 1

    def cmd_daemon(self, action: str) -> int:
        if action == "start":
            ok = self.rpc_client.ensure_daemon_running()
            print("[OK] aria2c daemon is running." if ok else "[ERR] Failed to start aria2c daemon.")
            return 0 if ok else 1
        if action == "stop":
            if not self.rpc_client.ping():
                print("[INFO] aria2c daemon is already stopped.")
                return 0
            try:
                self.rpc_client.call("aria2.saveSession")
                self.rpc_client.call("aria2.shutdown")
                print("[OK] aria2c daemon shutdown requested.")
                return 0
            except Exception as exc:
                self.logger.error("Failed to stop aria2c daemon: %s", exc)
                return 1
        if action == "restart":
            self.cmd_daemon("stop")
            time.sleep(0.6)
            return self.cmd_daemon("start")
        return 1

    # ------------------------------------------------------------------
    # 2. LIST, INSPECT & PROBE (DIAGNOSTICS)
    # ------------------------------------------------------------------
    def cmd_list(self, filter_type: str = "all", as_json: bool = False) -> int:
        if not self.ensure_backend():
            return 1

        keys = [
            "gid", "status", "totalLength", "completedLength",
            "downloadSpeed", "connections", "dir", "files",
            "bittorrent", "infoHash", "errorMessage", "errorCode",
        ]

        active = self.rpc_client.call("aria2.tellActive", [keys]) or []
        waiting = self.rpc_client.call("aria2.tellWaiting", [0, 1000, keys]) or []
        stopped = self.rpc_client.call("aria2.tellStopped", [0, 1000, keys]) or []
        global_stat = self.rpc_client.call("aria2.getGlobalStat", []) or {}

        all_items = active + waiting + stopped
        if filter_type != "all":
            all_items = [i for i in all_items if i.get("status") == filter_type]

        if as_json:
            print(json.dumps({"global": global_stat, "tasks": all_items}, indent=2, ensure_ascii=False))
            return 0

        print(
            f"=== Tasks: {len(all_items)} | Global Speed: {format_speed(int(global_stat.get('downloadSpeed', 0)))} "
            f"| Active: {global_stat.get('numActive', 0)} ==="
        )
        print(f"{'GID':<16} {'STATUS':<10} {'SIZE':<11} {'LOADED':<11} {'SPEED':<11} {'ETA':<9} {'PROG':<7} {'NAME'}")
        print("-" * 105)

        for item in all_items:
            gid = item.get("gid", "")
            status = item.get("status", "")
            total_b = int(item.get("totalLength", 0))
            comp_b = int(item.get("completedLength", 0))
            speed = int(item.get("downloadSpeed", 0))
            prog = (comp_b / total_b * 100.0) if total_b > 0 else (100.0 if status == "complete" else 0.0)
            eta = format_eta(total_b, comp_b, speed) if status == "active" else "~"
            name = resolve_display_name(item)
            if status == "error" and item.get("errorMessage"):
                name = f"{name} [ERR {item.get('errorCode', '?')}: {item.get('errorMessage')}]"

            print(
                f"{gid:<16} {status:<10} {format_bytes(total_b):<11} {format_bytes(comp_b):<11} "
                f"{format_speed(speed):<11} {eta:<9} {prog:>5.1f}%  {name}"
            )
        return 0

    def cmd_inspect(self, gid: str, as_json: bool = False) -> int:
        if not self.ensure_backend():
            return 1
        try:
            info = self.rpc_client.call("aria2.tellStatus", [gid]) or {}
        except Exception as exc:
            self.logger.error("Could not inspect GID %s: %s", gid, exc)
            return 1

        if as_json:
            print(json.dumps(info, indent=2, ensure_ascii=False))
            return 0

        total_b = int(info.get("totalLength", 0))
        comp_b = int(info.get("completedLength", 0))
        speed = int(info.get("downloadSpeed", 0))
        prog = (comp_b / total_b * 100.0) if total_b > 0 else 0.0
        print(f"=== Task Inspection: {gid} ===")
        print(f"Name:         {resolve_display_name(info)}")
        print(f"Status:       {info.get('status')}")
        print(f"Progress:     {prog:.2f}% ({format_bytes(comp_b)} / {format_bytes(total_b)})")
        print(f"Speed / ETA:  {format_speed(speed)} | {format_eta(total_b, comp_b, speed)}")
        print(f"Connections:  {info.get('connections', 0)}")
        print(f"Save Dir:     {info.get('dir', '')}")
        print(f"Source URI:   {resolve_source_uri(info)}")
        if info.get("errorCode") or info.get("errorMessage"):
            print(f"Error:        [{info.get('errorCode')}] {info.get('errorMessage')}")
        files = info.get("files", [])
        if files:
            print(f"Files ({len(files)}):")
            for f in files:
                print(f"  - {f.get('path') or '(unnamed)'} ({format_bytes(int(f.get('length', 0)))})")
        return 0

    def cmd_probe(self, links: List[str], as_json: bool = False) -> int:
        extracted: List[str] = []
        for raw in links:
            extracted.extend(extract_smart_links(raw))
        if not extracted:
            self.logger.error("No valid links found to probe.")
            return 1

        report = []
        for link in extracted:
            is_cdn = AllDebridClient.is_direct_cdn_link(link)
            is_sup = self.ad_client.is_host_supported(link)
            url_fn = AllDebridClient.extract_url_filename(link)
            entry: Dict[str, Any] = {
                "url": link,
                "is_direct_cdn": is_cdn,
                "alldebrid_supported": is_sup,
                "url_path_filename": url_fn or "(generic/none)",
            }

            if link.lower().startswith("magnet:?"):
                entry["type"] = "magnet"
            elif is_cdn or not is_sup or not self.ad_client.api_key:
                entry["type"] = "alldebrid_cdn" if is_cdn else "direct_http"
                http_meta = AllDebridClient.probe_direct_http_metadata(link)
                entry["http_probe"] = http_meta
                entry["resolved_filename"] = http_meta.get("filename") or "(auto via aria2 Content-Disposition)"
                entry["size_bytes"] = http_meta.get("size", 0)
                entry["size_human"] = format_bytes(int(http_meta.get("size", 0) or 0))
            else:
                entry["type"] = "alldebrid_hoster"
                try:
                    infos = self.ad_client.get_link_infos([link])
                    entry["alldebrid_info"] = infos[0] if infos else {}
                    if infos and "error" not in infos[0]:
                        entry["resolved_filename"] = infos[0].get("filename", "")
                        entry["size_bytes"] = int(infos[0].get("size", 0) or 0)
                        entry["size_human"] = format_bytes(entry["size_bytes"])
                except AllDebridError as exc:
                    entry["alldebrid_error"] = {"code": exc.code, "message": exc.message}

            report.append(entry)

        if as_json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0

        for idx, r in enumerate(report, 1):
            print(f"--- [{idx}] {r['url']} ---")
            print(f"  Type:               {r.get('type')}")
            print(f"  AllDebrid CDN:      {r['is_direct_cdn']} | Supported Host: {r['alldebrid_supported']}")
            print(f"  URL Path Filename:  {r['url_path_filename']}")
            if "http_probe" in r:
                hp = r["http_probe"]
                print(f"  HTTP Status:        {hp.get('status')} | Content-Type: {hp.get('content_type')}")
                print(f"  Final URL:          {hp.get('final_url')}")
                print(f"  Content-Disposition:{hp.get('content_disposition') or '(none)'}")
            if "alldebrid_error" in r:
                print(f"  AllDebrid Error:    [{r['alldebrid_error']['code']}] {r['alldebrid_error']['message']}")
            print(f"  Resolved Filename:  {r.get('resolved_filename', 'N/A')}")
            print(f"  Size:               {r.get('size_human', 'Unknown')}")
        return 0

    # ------------------------------------------------------------------
    # 3. ADD & RESOLVE LINKS
    # ------------------------------------------------------------------
    def _resolve_and_enqueue_single(
        self,
        link: str,
        target_dir: str,
        use_ad: bool,
        custom_name: str,
        priority: str,
    ) -> int:
        resolved_url = link
        target_filename = custom_name

        if AllDebridClient.is_direct_cdn_link(link):
            self.logger.debug("Direct AllDebrid CDN detected -> bypassing unlock: %s", link)
            if not target_filename:
                target_filename = AllDebridClient.extract_url_filename(link)
                if not target_filename:
                    meta = AllDebridClient.probe_direct_http_metadata(link)
                    target_filename = meta.get("filename", "")
        elif use_ad:
            if not self.ad_client.api_key:
                self.logger.warning("AllDebrid requested but API key is missing. Falling back to direct.")
            elif self.ad_client.is_host_supported(link):
                self.logger.info("Resolving via AllDebrid: %s", link)
                try:
                    if link.lower().startswith("magnet:?"):
                        self.logger.info("Uploading magnet to AllDebrid cloud...")
                        up = self.ad_client.upload_magnets([link])
                        if up and up[0].get("ready"):
                            mid = up[0]["id"]
                            files_data = self.ad_client.get_magnet_files([mid])
                            if files_data:
                                flat = AllDebridClient.flatten_magnet_files_tree(files_data[0].get("files", []))
                                added = 0
                                for entry in flat:
                                    sub = entry.get("subpath", "")
                                    f_dir = str(Path(target_dir) / sub) if sub else target_dir
                                    Path(f_dir).mkdir(parents=True, exist_ok=True)
                                    unlocked = self.ad_client.unlock_link(entry["link"])
                                    d_url = unlocked.get("link", entry["link"])
                                    f_name = unlocked.get("filename") or entry["filename"]
                                    gid = self.rpc_client.add_uri([d_url], f_dir, f_name)
                                    self._apply_priority(gid, priority)
                                    print(f"[OK] Added {f_name} -> GID: {gid}")
                                    added += 1
                                return added
                        else:
                            self.logger.warning("Magnet not cached on AllDebrid yet. Falling back to aria2 P2P.")
                    elif link.lower().endswith(".torrent") and Path(link).exists():
                        up_files = self.ad_client.upload_torrent_file(link)
                        if up_files and up_files[0].get("ready"):
                            tid = up_files[0]["id"]
                            files_data = self.ad_client.get_magnet_files([tid])
                            if files_data:
                                flat = AllDebridClient.flatten_magnet_files_tree(files_data[0].get("files", []))
                                added = 0
                                for entry in flat:
                                    unlocked = self.ad_client.unlock_link(entry["link"])
                                    d_url = unlocked.get("link", entry["link"])
                                    f_name = unlocked.get("filename") or entry["filename"]
                                    gid = self.rpc_client.add_uri([d_url], target_dir, f_name)
                                    self._apply_priority(gid, priority)
                                    print(f"[OK] Added {f_name} -> GID: {gid}")
                                    added += 1
                                return added
                    else:
                        unlocked = self.ad_client.unlock_link(link)
                        if unlocked.get("delayed"):
                            delayed_id = int(unlocked["delayed"])
                            self.logger.info("AllDebrid delayed link (id=%d), waiting...", delayed_id)
                            for _ in range(36):
                                time.sleep(5)
                                dres = self.ad_client.check_delayed(delayed_id)
                                if int(dres.get("status", 3)) == 2 and dres.get("link"):
                                    resolved_url = dres["link"]
                                    break
                                if int(dres.get("status", 3)) == 3:
                                    break
                        else:
                            resolved_url = unlocked.get("link", link)
                        if not target_filename:
                            fn = unlocked.get("filename", "")
                            if not AllDebridClient.is_generic_filename(fn):
                                target_filename = fn
                except AllDebridError as exc:
                    if exc.code in ("LINK_HOST_NOT_SUPPORTED", "LINK_NOT_SUPPORTED"):
                        try:
                            extracted_subs = self.ad_client.extract_redirector(link)
                            if extracted_subs:
                                added = 0
                                for sub_l in extracted_subs:
                                    added += self._resolve_and_enqueue_single(sub_l, target_dir, use_ad, "", priority)
                                return added
                        except Exception:
                            pass
                    self.logger.warning("AllDebrid resolution failed ([%s] %s). Falling back to aria2.", exc.code, exc.message)

        try:
            gid = self.rpc_client.add_uri([resolved_url], target_dir, target_filename)
            self._apply_priority(gid, priority)
            print(f"[OK] Added -> GID: {gid} | File: {target_filename or '(auto)'} | Dir: {target_dir}")
            return 1
        except Exception as exc:
            self.logger.error("Failed to enqueue '%s': %s", link, exc)
            return 0

    def _apply_priority(self, gid: str, priority: str) -> None:
        p = (priority or "normal").lower()
        try:
            if p == "high":
                self.rpc_client.change_position(gid, 0, "POS_SET")
            elif p == "low":
                self.rpc_client.change_position(gid, 9999, "POS_SET")
        except Exception:
            pass

    def cmd_add(
        self,
        links: List[str],
        save_dir: str = "",
        subfolder: str = "",
        use_ad: bool = False,
        custom_name: str = "",
        priority: str = "normal",
        watch_after: bool = False,
    ) -> int:
        if not self.ensure_backend():
            return 1

        extracted: List[str] = []
        for raw in links:
            extracted.extend(extract_smart_links(raw))

        if not extracted:
            self.logger.error("No valid HTTP/FTP/Magnet/Torrent links provided or extracted.")
            return 1

        base_dir = Path(save_dir.strip() or self.settings.get("default_download_dir", AppConfig.get_default_download_dir()))
        if subfolder.strip():
            base_dir = base_dir / subfolder.strip().strip("/\\")
        target_dir = str(base_dir)
        base_dir.mkdir(parents=True, exist_ok=True)

        self.logger.info("Processing %d item(s) -> %s (AllDebrid=%s)", len(extracted), target_dir, use_ad)

        success_count = 0
        for link in extracted:
            success_count += self._resolve_and_enqueue_single(link, target_dir, use_ad, custom_name, priority)

        if success_count > 0 and watch_after:
            return self.cmd_watch(interval=1.0)
        return 0 if success_count > 0 else 1

    # ------------------------------------------------------------------
    # 4. TASK CONTROL ACTIONS
    # ------------------------------------------------------------------
    def cmd_action(self, action: str, gid: str) -> int:
        if not self.ensure_backend():
            return 1

        try:
            if action == "pause":
                self.rpc_client.pause(gid)
                print(f"[OK] Paused task {gid}")
            elif action == "resume":
                self.rpc_client.unpause(gid)
                print(f"[OK] Resumed task {gid}")
            elif action == "remove":
                st = "active"
                try:
                    info = self.rpc_client.call("aria2.tellStatus", [gid, ["status"]]) or {}
                    st = info.get("status", "active")
                except Exception:
                    pass
                self.rpc_client.remove(gid, st)
                print(f"[OK] Removed task {gid}")
            elif action == "retry":
                info = self.rpc_client.call("aria2.tellStatus", [gid]) or {}
                uri = resolve_source_uri(info)
                save_dir = info.get("dir", self.settings.get("default_download_dir", AppConfig.get_default_download_dir()))
                if not uri:
                    self.logger.error("Cannot retry %s: source URI not found.", gid)
                    return 1
                self.rpc_client.remove(gid, info.get("status", "error"))
                new_gid = self.rpc_client.add_uri([uri], save_dir)
                print(f"[OK] Retried {gid} -> new GID: {new_gid}")
            elif action == "pause-all":
                self.rpc_client.pause_all()
                print("[OK] Paused all tasks")
            elif action == "resume-all":
                self.rpc_client.unpause_all()
                print("[OK] Resumed all tasks")
            elif action == "purge":
                self.rpc_client.call("aria2.purgeDownloadResult")
                print("[OK] Purged completed/error/removed results from aria2c.")
            return 0
        except Exception as exc:
            self.logger.error("Action '%s' failed for GID %s: %s", action, gid, exc)
            return 1

    def cmd_priority(self, gid: str, level: str) -> int:
        if not self.ensure_backend():
            return 1
        pos_map = {"high": 0, "normal": 50, "low": 9999}
        pos = pos_map.get(level.lower(), 50)
        try:
            new_pos = self.rpc_client.change_position(gid, pos, "POS_SET")
            print(f"[OK] Task {gid} priority set to {level.upper()} (queue position: {new_pos})")
            return 0
        except Exception as exc:
            self.logger.error("Failed to set priority for %s: %s", gid, exc)
            return 1

    def cmd_move(self, gid: str, new_dir: str) -> int:
        if not self.ensure_backend():
            return 1
        target = str(Path(new_dir.strip()).expanduser())
        Path(target).mkdir(parents=True, exist_ok=True)
        try:
            self.rpc_client.change_item_dir(gid, target)
            print(f"[OK] Updated save directory for {gid} -> {target}")
            return 0
        except Exception as exc:
            self.logger.error("Failed to move %s: %s", gid, exc)
            return 1

    # ------------------------------------------------------------------
    # 5. LIVE WATCH DASHBOARD
    # ------------------------------------------------------------------
    def cmd_watch(self, interval: float = 1.0, show_all: bool = False) -> int:
        if not self.ensure_backend():
            return 1

        keys = ["gid", "status", "totalLength", "completedLength", "downloadSpeed", "connections", "files", "bittorrent"]
        try:
            while True:
                active = self.rpc_client.call("aria2.tellActive", [keys]) or []
                waiting = self.rpc_client.call("aria2.tellWaiting", [0, 50, keys]) or [] if show_all else []
                stat = self.rpc_client.call("aria2.getGlobalStat", []) or {}
                speed_str = format_speed(int(stat.get("downloadSpeed", 0)))

                lines = [
                    f"=== DMAN Live Monitor (Ctrl+C to exit) ===",
                    f"Active: {stat.get('numActive', 0)} | Waiting: {stat.get('numWaiting', 0)} | "
                    f"Stopped: {stat.get('numStopped', 0)} | Global Speed: {speed_str}",
                    "-" * 96,
                ]

                rows = active + waiting
                if not rows:
                    lines.append("  No active downloads right now...")
                else:
                    for item in rows[:20]:
                        gid = item.get("gid", "")
                        t_b = int(item.get("totalLength", 0))
                        c_b = int(item.get("completedLength", 0))
                        spd = int(item.get("downloadSpeed", 0))
                        prog = (c_b / t_b * 100.0) if t_b > 0 else 0.0
                        bar_w = 20
                        filled = int(bar_w * prog / 100.0)
                        bar = "#" * filled + "-" * (bar_w - filled)
                        eta = format_eta(t_b, c_b, spd)
                        name = resolve_display_name(item)[:36]
                        lines.append(
                            f"{gid:<16} [{bar}] {prog:5.1f}%  {format_speed(spd):<11} ETA:{eta:<8} {name}"
                        )

                # Clear screen and redraw cleanly
                sys.stdout.write("\033[2J\033[H" + "\n".join(lines) + "\n")
                sys.stdout.flush()
                time.sleep(max(0.2, interval))
        except KeyboardInterrupt:
            print("\nWatch stopped.")
            return 0

    # ------------------------------------------------------------------
    # 6. CONFIG, ALLDEBRID & LOGS
    # ------------------------------------------------------------------
    def cmd_config(self, action: str, key: str = "", value: str = "", show_secret: bool = False) -> int:
        if action == "show":
            data = self.settings.as_dict()
            if not show_secret and data.get("alldebrid_api_key"):
                k = str(data["alldebrid_api_key"])
                data["alldebrid_api_key"] = k[:4] + "..." + k[-4:] if len(k) > 8 else "***"
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0
        if action == "get":
            if not key:
                self.logger.error("Provide a setting key.")
                return 1
            print(json.dumps({key: self.settings.get(key)}, ensure_ascii=False))
            return 0
        if action == "set":
            if not key:
                self.logger.error("Provide a setting key and value.")
                return 1
            current = self.settings.get(key)
            parsed_val: Any = value
            if isinstance(current, bool):
                parsed_val = value.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(current, int):
                parsed_val = int(value)
            self.settings.set(key, parsed_val)
            if self.rpc_client.ping():
                self.rpc_client.apply_global_settings()
            print(f"[OK] Set {key} = {parsed_val!r}")
            return 0
        return 1

    def cmd_alldebrid(self, action: str, link: str = "", as_json: bool = False) -> int:
        if not self.ad_client.api_key:
            self.logger.error("AllDebrid API key is not configured. Use: config set alldebrid_api_key <KEY>")
            return 1
        try:
            if action == "info":
                user = self.ad_client.get_user_info(force_refresh=True)
                domains = self.ad_client.get_supported_domains()
                payload = {"user": user, "supported_domains_count": len(domains)}
                if as_json:
                    print(json.dumps(payload, indent=2, ensure_ascii=False))
                else:
                    print(f"Username:  {user.get('username')}")
                    print(f"Premium:   {user.get('isPremium')} (Trial: {user.get('isTrial')})")
                    print(f"Domains:   {len(domains)} supported hosts")
                return 0
            if action == "unlock":
                if not link:
                    self.logger.error("Provide a URL to unlock.")
                    return 1
                res = self.ad_client.unlock_link(link)
                print(json.dumps(res, indent=2, ensure_ascii=False))
                return 0
        except AllDebridError as exc:
            self.logger.error("AllDebrid error [%s]: %s", exc.code, exc.message)
            return 1
        return 1

    def cmd_logs(self, lines: int = 50, follow: bool = False) -> int:
        log_path = AppConfig.get_log_file()
        if not log_path.exists():
            print(f"No log file yet at {log_path}")
            return 0

        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
            for line in all_lines[-lines:]:
                sys.stdout.write(line)
            sys.stdout.flush()

            if follow:
                try:
                    while True:
                        line = f.readline()
                        if line:
                            sys.stdout.write(line)
                            sys.stdout.flush()
                        else:
                            time.sleep(0.25)
                except KeyboardInterrupt:
                    print("\nStopped tailing logs.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parent_parser = argparse.ArgumentParser(add_help=False)
    parent_parser.add_argument("--debug", "-d", action="store_true", help="Enable verbose debug tracing (links, HTTP headers, API, RPC)")
    parent_parser.add_argument("--verbose", "-v", action="store_true", help="Print extended detailed output")

    parser = argparse.ArgumentParser(
        prog="python main.py cli",
        description="DMAN Full Terminal CLI & Debug Controller",
        parents=[parent_parser],
    )

    subparsers = parser.add_subparsers(dest="command", help="Available CLI commands")

    # status
    p_status = subparsers.add_parser("status", parents=[parent_parser], help="Show aria2c, disk space & AllDebrid status")
    p_status.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    # daemon
    p_daemon = subparsers.add_parser("daemon", parents=[parent_parser], help="Control background aria2c daemon")
    p_daemon.add_argument("daemon_action", choices=["start", "stop", "restart"], help="Daemon action")

    # list
    p_list = subparsers.add_parser("list", parents=[parent_parser], help="List downloads")
    p_list.add_argument("--filter", choices=["all", "active", "waiting", "paused", "complete", "error"], default="all")
    p_list.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    # inspect
    p_inspect = subparsers.add_parser("inspect", parents=[parent_parser], help="Inspect full details of a task by GID")
    p_inspect.add_argument("gid", help="Task GID")
    p_inspect.add_argument("--json", action="store_true", help="Output raw aria2 JSON")

    # probe
    p_probe = subparsers.add_parser("probe", parents=[parent_parser], help="Analyze links (HTTP headers, Content-Disposition, AllDebrid) without downloading")
    p_probe.add_argument("links", nargs="+", help="One or more URLs / Magnets to diagnose")
    p_probe.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    # add
    p_add = subparsers.add_parser("add", parents=[parent_parser], help="Add one or more download links / magnets / .torrent files")
    p_add.add_argument("links", nargs="+", help="Direct URLs, Magnet URIs, or .torrent paths")
    p_add.add_argument("--dir", dest="save_dir", default="", help="Custom destination folder")
    p_add.add_argument("--subfolder", default="", help="Optional subfolder inside destination")
    p_add.add_argument("-o", "--out", default="", help="Custom output filename")
    p_add.add_argument("--alldebrid", dest="use_ad", action="store_true", default=None, help="Force route via AllDebrid")
    p_add.add_argument("--no-alldebrid", dest="use_ad", action="store_false", help="Force bypass AllDebrid")
    p_add.add_argument("--priority", choices=["high", "normal", "low"], default="normal", help="Queue priority")
    p_add.add_argument("--watch", action="store_true", help="Open live monitor immediately after adding")

    # task controls
    for act, desc in [
        ("pause", "Pause task by GID"),
        ("resume", "Resume task by GID"),
        ("retry", "Retry failed/stopped task by GID"),
        ("remove", "Remove task by GID"),
    ]:
        p_act = subparsers.add_parser(act, parents=[parent_parser], help=desc)
        p_act.add_argument("gid", help="Task GID")

    subparsers.add_parser("pause-all", parents=[parent_parser], help="Pause all active tasks")
    subparsers.add_parser("resume-all", parents=[parent_parser], help="Resume all paused tasks")
    subparsers.add_parser("purge", parents=[parent_parser], help="Purge completed/error/removed tasks from aria2c")

    # priority & move
    p_prio = subparsers.add_parser("priority", parents=[parent_parser], help="Change task priority")
    p_prio.add_argument("gid", help="Task GID")
    p_prio.add_argument("level", choices=["high", "normal", "low"], help="Priority level")

    p_move = subparsers.add_parser("move", parents=[parent_parser], help="Change save directory for a task")
    p_move.add_argument("gid", help="Task GID")
    p_move.add_argument("new_dir", help="New destination directory")

    # watch
    p_watch = subparsers.add_parser("watch", parents=[parent_parser], help="Live terminal download monitor")
    p_watch.add_argument("--interval", type=float, default=1.0, help="Refresh interval in seconds")
    p_watch.add_argument("--all", dest="show_all", action="store_true", help="Include waiting tasks")

    # config
    p_cfg = subparsers.add_parser("config", parents=[parent_parser], help="View or modify DMAN settings")
    p_cfg.add_argument("cfg_action", choices=["show", "get", "set"], help="Config action")
    p_cfg.add_argument("key", nargs="?", default="", help="Setting key")
    p_cfg.add_argument("value", nargs="?", default="", help="New value (for 'set')")
    p_cfg.add_argument("--show-secret", action="store_true", help="Do not mask API keys in 'show'")

    # alldebrid
    p_ad = subparsers.add_parser("alldebrid", parents=[parent_parser], help="AllDebrid account info & link unlock test")
    p_ad.add_argument("ad_action", choices=["info", "unlock"], help="AllDebrid action")
    p_ad.add_argument("link", nargs="?", default="", help="Link to unlock (for 'unlock')")
    p_ad.add_argument("--json", action="store_true", help="Output JSON")

    # logs
    p_logs = subparsers.add_parser("logs", parents=[parent_parser], help="Show or follow DMAN debug log file")
    p_logs.add_argument("-n", "--lines", type=int, default=50, help="Number of recent lines to display")
    p_logs.add_argument("-f", "--follow", action="store_true", help="Follow live log output (like tail -f)")

    return parser


def run_cli(args: List[str]) -> int:
    parser = build_parser()
    parsed = parser.parse_args(args)

    from cli.logger import setup_cli_logging
    setup_cli_logging(debug=parsed.debug, verbose=parsed.verbose)

    cli = DMANCli(debug=parsed.debug, verbose=parsed.verbose)

    if parsed.command == "status":
        return cli.cmd_status(as_json=parsed.json)
    if parsed.command == "daemon":
        return cli.cmd_daemon(parsed.daemon_action)
    if parsed.command == "list":
        return cli.cmd_list(filter_type=parsed.filter, as_json=parsed.json)
    if parsed.command == "inspect":
        return cli.cmd_inspect(parsed.gid, as_json=parsed.json)
    if parsed.command == "probe":
        return cli.cmd_probe(parsed.links, as_json=parsed.json)
    if parsed.command == "add":
        use_ad = bool(cli.settings.get("alldebrid_enabled", False)) if parsed.use_ad is None else parsed.use_ad
        return cli.cmd_add(
            parsed.links,
            save_dir=parsed.save_dir,
            subfolder=parsed.subfolder,
            use_ad=use_ad,
            custom_name=parsed.out,
            priority=parsed.priority,
            watch_after=parsed.watch,
        )
    if parsed.command in ("pause", "resume", "retry", "remove"):
        return cli.cmd_action(parsed.command, parsed.gid)
    if parsed.command in ("pause-all", "resume-all", "purge"):
        return cli.cmd_action(parsed.command, "")
    if parsed.command == "priority":
        return cli.cmd_priority(parsed.gid, parsed.level)
    if parsed.command == "move":
        return cli.cmd_move(parsed.gid, parsed.new_dir)
    if parsed.command == "watch":
        return cli.cmd_watch(interval=parsed.interval, show_all=parsed.show_all)
    if parsed.command == "config":
        return cli.cmd_config(parsed.cfg_action, key=parsed.key, value=parsed.value, show_secret=parsed.show_secret)
    if parsed.command == "alldebrid":
        return cli.cmd_alldebrid(parsed.ad_action, link=parsed.link, as_json=parsed.json)
    if parsed.command == "logs":
        return cli.cmd_logs(lines=parsed.lines, follow=parsed.follow)

    parser.print_help()
    return 0
