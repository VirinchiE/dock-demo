"""Decide which data link to use. Pure functions only, so every case is unit-tested."""
import json
import re

SUPPORTED_NODES = ("lenovo_tb310xu", "nxp_imx95")


def candidates(host_transports, node_profile, gadget_hal, forced="auto"):
    """Links to try, best first. node_profile is {} if the node app didn't answer."""
    if forced != "auto":
        return [forced]
    ncm_ok = ncm_capable(gadget_hal)
    # Without a profile, only use NCM if the gadget HAL is known to support it.
    wanted = node_transports(node_profile) or (["ncm", "rndis"] if ncm_ok else ["rndis"])
    if ncm_ok is False:
        wanted = [t for t in wanted if t != "ncm"]
    return [t for t in wanted if t in host_transports] + ["adb_forward"]


def explain(chosen, host_transports, host_name, node_profile, gadget_hal,
            forced="auto", failed=(), switch_by="hub over adb"):
    """The log line that says which link was chosen and why."""
    why = []
    if forced != "auto":
        why.append("forced in hub/config.py")
    elif chosen != "ncm":
        wanted = node_transports(node_profile)
        if not node_profile:
            why.append("the node app gave no profile")
        if "ncm" in wanted and ncm_capable(gadget_hal) is False:
            why.append(f"node prefers ncm but gadget HAL is {gadget_hal}")
        elif wanted and "ncm" not in wanted:
            why.append(f"node supports only {', '.join(wanted)}")
        if "ncm" in wanted and "ncm" not in host_transports:
            why.append(f"host {host_name} has no NCM")
    why += [f"{t} failed" for t in failed]
    why = why or ["preferred by both sides"]
    switched = "" if chosen == "adb_forward" else f"; USB mode switched by the {switch_by}"
    return f"Transport: {chosen} ({'; '.join(why)}{switched})"


def node_transports(node_profile):
    value = node_profile.get("supported_transports")
    return [t for t in value if t in ("ncm", "rndis")] if isinstance(value, list) else []


def ncm_capable(gadget_hal):
    """True or False from a version such as 'V1_2'; None if it is unknown."""
    m = re.search(r"V(\d+)_(\d+)", gadget_hal or "")
    return (int(m[1]), int(m[2])) >= (1, 2) if m else None


def parse_broadcast(output):
    """The JSON a node broadcast returned, or {}. adb prints: result=0, data="{...}" """
    m = re.search(r'data="(.*)"', output, re.S)  # greedy: the JSON itself contains quotes
    try:
        data = json.loads(m[1]) if m else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def usb_mode_matches(functions, mode):
    """Does the output of 'svc usb getFunctions' show that this mode is active?"""
    if mode == "charging":
        return functions in ("", "none")
    return mode in re.split(r"[,\s]+", functions)
