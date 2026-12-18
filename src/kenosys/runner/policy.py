"""argv grammar, noise classification and scope enforcement.

The UI may *preview* a decision, but it never decides. Every run is evaluated
again here, on the server, against the case scope and the current network
posture.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from ..config import Config
from ..util import host_from_url, is_private_host, scope_contains

NETWORK_TOOLS = {
    "dig",
    "whois",
    "nmap",
    "curl",
    "httpx",
    "ffuf",
    "gobuster",
    "feroxbuster",
    "nuclei",
    "nikto",
    "wpscan",
    "hydra",
    "sqlmap",
    "ssh",
    "nc",
    "netcat",
    "openssl",
    "masscan",
    "dnsx",
    "subfinder",
    "amass",
}

NOISE = {
    "dig": "passive",
    "whois": "passive",
    "curl": "low",
    "httpx": "low",
    "nmap": "by_flags",
    "ffuf": "medium",
    "gobuster": "medium",
    "feroxbuster": "medium",
    "nuclei": "medium",
    "nikto": "medium",
    "wpscan": "medium",
    "hydra": "loud",
    "sqlmap": "loud",
    "ssh": "low",
    "nc": "medium",
    "netcat": "medium",
    "openssl": "low",
    "masscan": "loud",
    "dnsx": "low",
    "subfinder": "passive",
    "amass": "passive",
}

FLAG_VALUE_OPTS = {
    "-p",
    "--top-ports",
    "-o",
    "-oN",
    "-oX",
    "-oG",
    "-oA",
    "--script",
    "--exclude",
    "--exclude-ports",
    "--max-rate",
    "--min-rate",
    "--max-retries",
    "--host-timeout",
    "-w",
    "-H",
    "-u",
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--header",
    "--user-agent",
    "--proxy",
    "--output",
    "--url",
    "-c",
    "-t",
    "-rate",
    "-p",
}


@dataclass
class PolicyDecision:
    allowed: bool
    decision: str  # allow | deny | ask
    reason: str
    noise: str = "unknown"
    route: str = "blocked"  # netns | tor | direct | blocked
    prepared_argv: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    target: str | None = None
    requires: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "decision": self.decision,
            "reason": self.reason,
            "noise": self.noise,
            "route": self.route,
            "prepared_argv": self.prepared_argv,
            "warnings": self.warnings,
            "target": self.target,
            "requires": self.requires,
        }


def nmap_noise(argv: list[str]) -> str:
    joined = " ".join(argv)
    if re.search(r"(^|\s)(-T4|-T5|--min-rate|-sS|-sU|-O|-PE|-PP)(\s|$)", joined):
        return "loud"
    if "-sV" in argv or "--script" in argv:
        return "medium"
    return "low"


def classify(tool: str, argv: list[str]) -> str:
    if tool == "nmap":
        return nmap_noise(argv)
    return NOISE.get(tool, "unknown")


def _non_flag_args(argv: list[str]) -> list[str]:
    out: list[str] = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg.startswith("-"):
            base = arg.split("=", 1)[0]
            if "=" not in arg and base in FLAG_VALUE_OPTS:
                skip = True
            continue
        out.append(arg)
    return out


def extract_target(tool: str, argv: list[str]) -> str | None:
    if tool in {"curl", "httpx", "nuclei"}:
        for arg in argv:
            if arg.startswith(("http://", "https://")):
                return host_from_url(arg)
        for arg in _non_flag_args(argv):
            if "." in arg or arg.count(":") == 1:
                return host_from_url(arg if "://" in arg else f"//{arg}")
    if tool in {"ffuf", "gobuster", "feroxbuster", "nikto", "wpscan"}:
        for i, arg in enumerate(argv):
            if arg in {"-u", "--url"} and i + 1 < len(argv):
                return host_from_url(argv[i + 1])
            if arg.startswith(("http://", "https://")):
                return host_from_url(arg)
    if tool in {"nmap", "masscan", "nc", "netcat", "ssh"}:
        candidates = _non_flag_args(argv)
        if candidates:
            value = candidates[-1]
            if value.startswith(("http://", "https://")):
                value = host_from_url(value)
            return value.split("/")[0].split(":")[0]
    if tool in {"dig", "whois", "dnsx", "subfinder", "amass"}:
        candidates = _non_flag_args(argv)
        if candidates:
            return candidates[-1].lstrip("@").split(":")[0]
    if tool == "openssl":
        for i, arg in enumerate(argv):
            if arg in {"-connect", "-host"} and i + 1 < len(argv):
                return argv[i + 1].split(":")[0]
    return _non_flag_args(argv)[-1] if _non_flag_args(argv) else None


def _is_private_target(target: str) -> bool:
    return is_private_host(target)


def prepare_nmap(argv: list[str], tor_mode: bool) -> tuple[list[str], list[str], list[str]]:
    """Return (argv, warnings, requires). Raises ValueError on impossible flags."""
    forbidden = {
        "-sS": "SYN scan no funciona por Tor",
        "-sU": "UDP no se transporta por Tor",
        "-O": "detección de SO requiere paquetes crudos/ICMP",
        "-PE": "ICMP no pasa por Tor",
        "-PP": "ICMP no pasa por Tor",
        "-f": "fragmentar es teatro sobre Tor",
        "--mtu": "fragmentar es teatro sobre Tor",
        "-D": "los señuelos no aportan anonimato sobre Tor",
        "--spoof-mac": "no hay MAC en juego",
        "--source-port": "el puerto lo elige el kernel",
        "--data-length": "solo cambia tu propio stream",
    }
    cleaned = list(argv)
    warnings: list[str] = []
    requires: list[str] = []
    for flag, why in forbidden.items():
        if flag in cleaned:
            if tor_mode:
                raise ValueError(f"{flag}: {why}. Elige -sT y -Pn")
            cleaned.remove(flag)
            warnings.append(f"{flag} eliminado: {why}")
    if tor_mode:
        if "-sT" not in cleaned:
            cleaned.insert(0, "-sT")
        if "-Pn" not in cleaned:
            cleaned.insert(0, "-Pn")
        if "--max-rate" not in cleaned:
            cleaned.extend(["--max-rate", "50"])
        if "--max-retries" not in cleaned:
            cleaned.extend(["--max-retries", "1"])
        if "--host-timeout" not in cleaned:
            cleaned.extend(["--host-timeout", "90s"])
        if "-sV" in cleaned:
            requires.append("justificación para -sV (medium)")
        warnings.append("Perfil Tor: -sT -Pn, max-rate 50, sin SYN/UDP/OS-detect")
    return cleaned, warnings, requires


def evaluate(
    case: Any,
    tool: str,
    argv: list[str],
    intent: str,
    config: Config,
    netns_ready: bool,
    acknowledge_direct: bool = False,
) -> PolicyDecision:
    tool = tool.strip()
    argv = [str(a) for a in argv]
    if not tool or not re.fullmatch(r"[A-Za-z0-9_.+-]+", tool):
        return PolicyDecision(False, "deny", "Nombre de herramienta inválido")
    if tool not in NETWORK_TOOLS:
        return PolicyDecision(False, "deny", f"Herramienta fuera del catálogo: {tool}")

    noise = classify(tool, argv)
    profile = str(case.mode or "recon")
    tor_mode = str(config.get("network.tor", "strict")) == "strict"
    target = extract_target(tool, argv)
    warnings: list[str] = []
    requires: list[str] = []

    if not target:
        return PolicyDecision(False, "deny", "No se pudo determinar el objetivo en argv", noise=noise)

    if target.lower() in {"localhost", "127.0.0.1", "::1"}:
        warnings.append("Objetivo local: el tráfico no sale de la máquina")

    in_scope = scope_contains(case.scope or {}, target)
    private = _is_private_target(target)
    lab = profile == "lab"

    if not in_scope:
        if lab and acknowledge_direct:
            warnings.append(f"Objetivo fuera del alcance declarado: {target} (modo lab)")
        else:
            return PolicyDecision(
                False,
                "deny",
                f"Objetivo fuera del alcance del caso: {target}",
                noise=noise,
                target=target,
            )

    prepared = list(argv)
    if tool == "nmap":
        try:
            prepared, extra_warnings, extra_requires = prepare_nmap(prepared, tor_mode)
        except ValueError as exc:
            return PolicyDecision(False, "deny", str(exc), noise="loud", target=target)
        warnings.extend(extra_warnings)
        requires.extend(extra_requires)

    if noise == "loud":
        if not (lab and acknowledge_direct):
            return PolicyDecision(
                False,
                "deny",
                "Clase loud: requiere modo lab y confirmación directa explícita",
                noise=noise,
                target=target,
                warnings=warnings,
            )
        warnings.append("Clase loud: ejecución directa, auditada")
    if noise == "medium" and not intent.strip():
        return PolicyDecision(
            False,
            "ask",
            "Clase medium: escribe una justificación en el caso antes de ejecutar",
            noise=noise,
            target=target,
            requires=["intent"],
            warnings=warnings,
        )

    route = "blocked"
    if private or (lab and acknowledge_direct and not tor_mode):
        if not (lab and acknowledge_direct):
            return PolicyDecision(
                False,
                "deny",
                "Objetivo privado/local: cambia el caso a modo lab y confirma ejecución directa",
                noise=noise,
                target=target,
                warnings=warnings,
            )
        route = "direct"
        warnings.append("Ruta directa (lab): no anónima, todo queda auditado")
    else:
        if tor_mode and not netns_ready:
            return PolicyDecision(
                False,
                "deny",
                "Tor estricto: el namespace de red no está listo; no se ejecuta nada",
                noise=noise,
                target=target,
                warnings=warnings,
                requires=["netns"],
            )
        route = "netns" if tor_mode else "direct"

    if noise == "medium":
        requires.append("intent")
    return PolicyDecision(
        True,
        "allow",
        "Permitido por el perfil " + profile,
        noise=noise,
        route=route,
        prepared_argv=prepared,
        warnings=warnings,
        target=target,
        requires=requires,
    )
