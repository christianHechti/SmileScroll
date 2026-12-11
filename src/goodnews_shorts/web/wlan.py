"""Die Oberflaeche im heimischen WLAN -- fuers Handy.

Zwei Dinge braucht das, die der Server auf 127.0.0.1 nicht braucht:

**HTTPS.** Das Handy gibt das Mikrofon im Browser nur auf einer sicheren
Seite frei. Ein oeffentliches Zertifikat gibt es fuer eine Adresse im
eigenen WLAN nicht; deshalb eine eigene kleine Zertifizierungsstelle. Ihr
Zertifikat (``ca.crt``) wird einmal auf dem iPhone installiert und als
vertrauenswuerdig markiert. Das Server-Zertifikat darunter wird neu
ausgestellt, wenn sich die Adresse des Macs aendert -- die Stelle bleibt,
das Handy muss nichts neu installieren.

**Einen Schluessel.** Ohne ihn koennte jeder im WLAN Projekte loeschen oder
auf YouTube veroeffentlichen. Er wird einmal eingegeben (oder steckt im
Link) und bleibt dann als Cookie im Handy-Browser.

Alles liegt unter ``.zugang/wlan/`` -- ausserhalb des Git, nur fuer den
eigenen Nutzer lesbar, wie die Tokens der Plattformen.
"""

from __future__ import annotations

import ipaddress
import os
import secrets
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..errors import ConfigError
from ..log import get

log = get(__name__)

COOKIE = "wlan_zugang"
# Apple nimmt Server-Zertifikate von selbst installierten Stellen nur bis
# 825 Tage Laufzeit an; 397 ist die sichere Seite.
SERVER_TAGE = 397
CA_TAGE = 3650


@dataclass
class Zugang:
    ordner: Path
    schluessel: str
    ca: Path
    zertifikat: Path
    privat: Path
    rechnername: str
    adresse: str

    def links(self, port: int) -> list[str]:
        return [
            f"https://{self.rechnername}.local:{port}",
            f"https://{self.adresse}:{port}",
        ]


def rechnername() -> str:
    """Der Bonjour-Name des Macs, unter dem ihn das iPhone als ``name.local`` findet."""
    try:
        name = subprocess.run(
            ["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    return name or socket.gethostname().split(".")[0]


def _wlan_geraet() -> str:
    """Der Geraetename der WLAN-Karte, auf diesem Mac 'en0'."""
    try:
        ausgabe = subprocess.run(
            ["networksetup", "-listallhardwareports"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "en0"
    zeilen = ausgabe.splitlines()
    for i, zeile in enumerate(zeilen):
        if zeile.strip() in ("Hardware Port: Wi-Fi", "Hardware Port: WLAN"):
            for folgende in zeilen[i + 1 : i + 3]:
                if folgende.startswith("Device:"):
                    return folgende.split(":", 1)[1].strip()
    return "en0"


def wlan_adresse() -> str:
    """Die Adresse der WLAN-Karte -- nicht die, ueber die der Verkehr hinausgeht.

    Frueher: die Adresse auf dem Weg ins Netz. Mit eingeschaltetem VPN war das
    die Tunneladresse (10.13.13.17 statt 192.168.2.143, 20.10.2026); das
    Zertifikat galt dann fuer eine Adresse, die das Handy nicht erreicht.
    """
    try:
        adresse = subprocess.run(
            ["ipconfig", "getifaddr", _wlan_geraet()],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        adresse = ""
    if adresse:
        return adresse
    return _ausgangsadresse()


def _ausgangsadresse() -> str:
    """Rueckfall: die Adresse auf dem Weg ins Netz -- ohne ein Paket zu verschicken."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))  # UDP: verbindet nur logisch, sendet nichts
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _openssl(*args: str) -> None:
    lauf = subprocess.run(["openssl", *args], capture_output=True, text=True)
    if lauf.returncode != 0:
        raise ConfigError(
            "Das Zertifikat fuer den WLAN-Zugang liess sich nicht erzeugen.",
            hint=lauf.stderr.strip()[-400:],
        )


def _privat(pfad: Path) -> None:
    os.chmod(pfad, 0o600)


def _ca_anlegen(ordner: Path) -> None:
    _openssl("genrsa", "-out", str(ordner / "ca.key"), "2048")
    _privat(ordner / "ca.key")
    _openssl(
        "req", "-x509", "-new", "-key", str(ordner / "ca.key"), "-sha256",
        "-days", str(CA_TAGE), "-subj", "/CN=goodnews-shorts WLAN",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-out", str(ordner / "ca.crt"),
    )


def _server_anlegen(ordner: Path, name: str, adresse: str) -> None:
    namen = f"DNS:{name}.local,DNS:localhost,IP:127.0.0.1"
    if adresse != "127.0.0.1":
        namen += f",IP:{adresse}"
    (ordner / "server.ext").write_text(
        "basicConstraints=CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        f"subjectAltName={namen}\n",
        encoding="utf-8",
    )
    _openssl("genrsa", "-out", str(ordner / "server.key"), "2048")
    _privat(ordner / "server.key")
    _openssl("req", "-new", "-key", str(ordner / "server.key"),
             "-subj", f"/CN={name}.local", "-out", str(ordner / "server.csr"))
    _openssl(
        "x509", "-req", "-in", str(ordner / "server.csr"),
        "-CA", str(ordner / "ca.crt"), "-CAkey", str(ordner / "ca.key"), "-CAcreateserial",
        "-days", str(SERVER_TAGE), "-sha256", "-extfile", str(ordner / "server.ext"),
        "-out", str(ordner / "server.crt"),
    )
    (ordner / "server.fuer").write_text(f"{name} {adresse}", encoding="utf-8")


def einrichten(root: Path) -> Zugang:
    """Stelle, Server-Zertifikat und Schluessel -- anlegen, wo sie fehlen."""
    ordner = Path(root) / ".zugang" / "wlan"
    ordner.mkdir(parents=True, exist_ok=True)
    os.chmod(ordner.parent, 0o700)
    os.chmod(ordner, 0o700)

    name, adresse = rechnername(), wlan_adresse()
    if not (ordner / "ca.crt").exists():
        _ca_anlegen(ordner)
        log.info("WLAN: neue Zertifizierungsstelle angelegt -- einmal aufs iPhone")
    fuer = ordner / "server.fuer"
    if not (ordner / "server.crt").exists() or (
        fuer.read_text(encoding="utf-8") if fuer.exists() else ""
    ) != f"{name} {adresse}":
        _server_anlegen(ordner, name, adresse)
        log.info("WLAN: Server-Zertifikat ausgestellt", name=f"{name}.local", adresse=adresse)

    datei = ordner / "schluessel"
    if not datei.exists():
        # Acht Zeichen ohne Verwechsler (0/O, 1/l) -- er wird am Handy getippt.
        zeichen = "abcdefghijkmnpqrstuvwxyz23456789"
        datei.write_text("".join(secrets.choice(zeichen) for _ in range(8)), encoding="utf-8")
        _privat(datei)
    return Zugang(
        ordner=ordner,
        schluessel=datei.read_text(encoding="utf-8").strip(),
        ca=ordner / "ca.crt",
        zertifikat=ordner / "server.crt",
        privat=ordner / "server.key",
        rechnername=name,
        adresse=adresse,
    )


def schluessel_noetig(server_port: int | None, wlan_port: int | None, client: str | None) -> bool:
    """Ueber den WLAN-Port braucht jede Anfrage den Schluessel -- ausser vom Mac selbst.

    Der Server auf 127.0.0.1 bleibt, wie er war: Wer dort ankommt, sitzt am Mac.
    """
    if wlan_port is None or server_port != wlan_port:
        return False
    try:
        return not ipaddress.ip_address(client or "").is_loopback
    except ValueError:
        return True
