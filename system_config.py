import ctypes
import json
import os
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000
RULE_APP_IN = "LANMessenger_Auto_App_In"
RULE_UDP_IN = "LANMessenger_Auto_UDP_In"
BACKUP_STATE_FILE = ".net_state_backup.json"


def is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def request_admin_elevation() -> bool:
    """
    Перезапускає застосунок із правами адміністратора (UAC), якщо їх ще немає.
    Повертає True, якщо запущено новий процес з правами адміністратора (поточний слід завершити).
    Повертає False, якщо права вже є або користувач скасував запит UAC.
    """
    if os.name != "nt" or is_admin():
        return False

    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        executable = sys.executable
        script_path = os.path.abspath(sys.argv[0])
        params = subprocess.list2cmdline([script_path] + sys.argv[1:])

    try:
        ret = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            executable,
            params,
            os.getcwd(),
            1,
        )
        return ret > 32
    except Exception:
        return False


class SystemNetworkConfigurator:
    """
    Автоматично перемикає публічні мережеві профілі Windows у 'Приватну мережу'
    та додає тимчасові правила брандмауера при старті застосунку,
    а при закритті — повертає початкові налаштування назад.
    """

    def __init__(self, discovery_port: int = 37020):
        self.discovery_port = discovery_port
        self.changed_interfaces: list[int] = []
        self.firewall_rules_added: bool = False
        self.is_configured: bool = False
        self._restored: bool = False

    def _run_ps(self, command: str) -> tuple[int, str]:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode, result.stdout.strip()

    def _run_netsh(self, args: list[str]) -> int:
        result = subprocess.run(
            ["netsh"] + args,
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode

    def _load_previous_backup(self):
        if os.path.exists(BACKUP_STATE_FILE):
            try:
                with open(BACKUP_STATE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                saved = data.get("changed_interfaces", [])
                if isinstance(saved, list):
                    self.changed_interfaces = [int(i) for i in saved]
            except Exception:
                pass

    def _save_backup(self):
        try:
            with open(BACKUP_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"changed_interfaces": self.changed_interfaces}, f)
        except Exception:
            pass

    def _remove_backup(self):
        try:
            if os.path.exists(BACKUP_STATE_FILE):
                os.remove(BACKUP_STATE_FILE)
        except Exception:
            pass

    def apply(self) -> bool:
        if os.name != "nt" or not is_admin():
            return False

        self._restored = False
        self._load_previous_backup()

        ps_get = (
            "Get-NetConnectionProfile | ForEach-Object { "
            "[PSCustomObject]@{ "
            "InterfaceIndex = $_.InterfaceIndex; "
            "Category = $_.NetworkCategory.ToString() "
            "} } | ConvertTo-Json -Compress"
        )
        code, out = self._run_ps(ps_get)
        if code == 0 and out:
            try:
                profiles = json.loads(out)
                if isinstance(profiles, dict):
                    profiles = [profiles]

                for prof in profiles:
                    idx = int(prof["InterfaceIndex"])
                    category = prof.get("Category", "")
                    if category == "Public":
                        set_code, _ = self._run_ps(
                            f"Set-NetConnectionProfile -InterfaceIndex {idx} -NetworkCategory Private"
                        )
                        if set_code == 0 and idx not in self.changed_interfaces:
                            self.changed_interfaces.append(idx)
            except (json.JSONDecodeError, KeyError, ValueError):
                pass

        self._save_backup()
        self._delete_firewall_rules()

        exe_path = os.path.abspath(sys.executable)
        rc_app = self._run_netsh([
            "advfirewall", "firewall", "add", "rule",
            f"name={RULE_APP_IN}",
            "dir=in",
            "action=allow",
            f"program={exe_path}",
            "enable=yes",
            "profile=any",
        ])
        rc_udp = self._run_netsh([
            "advfirewall", "firewall", "add", "rule",
            f"name={RULE_UDP_IN}",
            "dir=in",
            "action=allow",
            "protocol=UDP",
            f"localport={self.discovery_port}",
            "enable=yes",
            "profile=any",
        ])

        self.firewall_rules_added = (rc_app == 0 or rc_udp == 0)
        self.is_configured = True
        return True

    def _delete_firewall_rules(self):
        self._run_netsh([
            "advfirewall", "firewall", "delete", "rule", f"name={RULE_APP_IN}"
        ])
        self._run_netsh([
            "advfirewall", "firewall", "delete", "rule", f"name={RULE_UDP_IN}"
        ])

    def restore(self):
        """Повертає профілі мережі у стан Public та видаляє тимчасові правила брандмауера."""
        if os.name != "nt" or self._restored:
            return
        self._restored = True

        if not is_admin():
            return

        for idx in self.changed_interfaces:
            self._run_ps(
                f"Set-NetConnectionProfile -InterfaceIndex {idx} -NetworkCategory Public"
            )
        self.changed_interfaces.clear()

        self._delete_firewall_rules()
        self.firewall_rules_added = False
        self.is_configured = False
        self._remove_backup()
