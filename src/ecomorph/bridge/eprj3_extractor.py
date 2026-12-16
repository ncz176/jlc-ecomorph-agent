"""从真实 JLCEDA Pro / EasyEDA Pro ``.eprj3`` 工程目录直接提取硬件语义图。

本模块只依赖 Python 3.10+ 标准库，直接读取磁盘上的 ``.eprj3`` 目录（无需启动客户端）：

- ``*.epcb2``（PCB）与 ``*.esch2``（原理图）均为按行分隔的记录流，每行形如
  ``<header_json>||<payload_json>``（部分记录的 ``||`` 之后为空，且行尾带一个 ``|``
  记录终止符）。
- 从 ``.epcb2`` 提取板框、器件、位号、锁定状态与 ``PAD_NET`` 引脚网络；
- 从 ``.esch2`` 提取器件参数（``Designator`` / ``Value`` / ``Part Number`` 等）以及
  ``SYMBOL``/``DEVICE`` 段中的 ``PIN`` 语义引脚名（``Pin Number`` -> ``Pin Name``）；
- 可选地用 ``netlist_json`` 或同级 ``*_bom.csv`` / ``*_build_report.json`` /
  ``v*_design.json`` 补充纯通用 ``CAP``/``RES`` 未内嵌 ``Value`` 的具体阻容值。

输出复用 :class:`ecomorph.auditor.semantic_graph.HardwareSemanticGraph`（此处以
``SemanticGraph`` 别名导出），并正确构建双向引脚与网络映射。
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Iterable

from ..auditor.semantic_graph import (
    BoardConstraints,
    ComponentNode,
    HardwareSemanticGraph,
    NetEdge,
    is_ground_net,
    parse_voltage,
)

# 与外部“SemanticGraph”约定的别名；真实类型即 HardwareSemanticGraph。
SemanticGraph = HardwareSemanticGraph

__all__ = ["SemanticGraph", "extract_semantic_graph_from_eprj3"]

_RECORD_SEP = "||"

# 器件属性键（大小写不敏感匹配）。
_ATTR_KEYS = {
    "designator": "designator",
    "name": "name",
    "value": "value",
    "part number": "part_number",
    "manufacturer part": "manufacturer_part",
    "device": "device",
    "footprint": "footprint",
    "footprintname": "footprint_name",
}

# 网络名 -> 电压（V）的确定性推导表。
_NET_VOLTAGE_EXACT: dict[str, float] = {
    "VBUS": 5.0,
    "VCC_5V": 5.0,
    "VCC5V": 5.0,
    "+5V": 5.0,
    "5V": 5.0,
    "5V0": 5.0,
    "3V3": 3.3,
    "VCC_3V3": 3.3,
    "VDD3V3": 3.3,
    "+3.3V": 3.3,
    "3.3V": 3.3,
    "12V": 12.0,
    "VIN_12V": 12.0,
    "GND": 0.0,
    "AGND": 0.0,
    "PGND": 0.0,
}

_DEVICE_NAME_HINTS = ("SHT30", "OLED", "AT24C", "MPU6050", "BME280", "I2C")


# ---------------------------------------------------------------------------
# 记录流解析
# ---------------------------------------------------------------------------


def _split_record(line: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """把一行 ``<header>||<payload>|`` 拆成两个 JSON 对象；失败返回 ``None``。"""
    line = line.strip()
    if not line:
        return None
    if line.endswith("|"):
        line = line[:-1].rstrip()
    if _RECORD_SEP in line:
        header_str, _, payload_str = line.partition(_RECORD_SEP)
    else:
        header_str, payload_str = line, ""
    header_str = header_str.strip()
    payload_str = payload_str.strip()
    try:
        header = json.loads(header_str)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(header, dict):
        return None
    payload: dict[str, Any] = {}
    if payload_str:
        try:
            payload = json.loads(payload_str)
        except (json.JSONDecodeError, TypeError):
            payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return header, payload


def _iter_records(path: Path) -> Iterable[tuple[dict[str, Any], dict[str, Any]]]:
    """逐行读取记录流，跳过无法解析的行。"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    for line in text.splitlines():
        record = _split_record(line)
        if record is not None:
            yield record


def _parse_device_name(value: Any) -> str:
    """把 ``attrs.DeviceName``（可能是 JSON 字符串或纯字符串）解析为器件名。"""
    if value is None:
        return ""
    if isinstance(value, dict):
        return str(value.get("name") or value.get("title") or "")
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return ""
        try:
            obj = json.loads(s)
        except (json.JSONDecodeError, TypeError):
            return s
        if isinstance(obj, dict):
            return str(obj.get("name") or obj.get("title") or "")
        return s
    return str(value)


def _norm_key(key: Any) -> str:
    return str(key or "").strip().lower()


def _ref_matches(refdes: str, prefix: str) -> bool:
    """判断位号是否形如 ``C1`` / ``R_CC1``（前缀后紧跟数字或下划线）。"""
    r = (refdes or "").strip().upper()
    if not r.startswith(prefix):
        return False
    if len(r) == 1:
        return True
    return r[1].isdigit() or r[1] == "_"


# ---------------------------------------------------------------------------
# .epcb2 解析
# ---------------------------------------------------------------------------


def _board_size_from_path(path: Any) -> tuple[float, float] | None:
    """把板框 ``path`` 换算为毫米 ``(w_mm, h_mm)``；坐标为 mil。"""
    if not isinstance(path, list) or not path:
        return None
    if path[0] == "R":
        # 矩形：["R", x, y, w, h, ...]
        if len(path) >= 5 and isinstance(path[3], (int, float)) and isinstance(path[4], (int, float)):
            return (round(float(path[3]) * 0.0254, 2), round(float(path[4]) * 0.0254, 2))
        return None
    # 多边形顶点数组：交替的 x/y 数值。
    nums = [v for v in path if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if len(nums) < 4:
        return None
    xs = nums[0::2]
    ys = nums[1::2]
    if not xs or not ys:
        return None
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    return (round(float(w) * 0.0254, 2), round(float(h) * 0.0254, 2))


def _parse_pad_net_id(header: dict[str, Any]) -> tuple[str, str] | None:
    """解析 ``PAD_NET`` 的 ``header.id`` -> ``(comp_id, pad_num)``。"""
    raw = header.get("id")
    if not isinstance(raw, str):
        return None
    try:
        arr = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(arr, list) and len(arr) >= 3 and arr[0] == "PAD_NET":
        return str(arr[1]), str(arr[2])
    return None


def _parse_epcb2(paths: Iterable[Path]) -> dict[str, Any]:
    """解析所有 ``.epcb2``，返回器件、引脚网络与板框尺寸。"""
    components: dict[str, dict[str, Any]] = {}
    pads: dict[str, dict[str, str]] = {}
    board_size: tuple[float, float] | None = None

    for path in paths:
        for header, payload in _iter_records(path):
            rtype = header.get("type")
            comp_id = header.get("id")

            if rtype == "COMPONENT" and isinstance(comp_id, str):
                attrs = payload.get("attrs") or {}
                entry = components.setdefault(
                    comp_id,
                    {
                        "device_name": _parse_device_name(attrs.get("DeviceName")),
                        "locked": bool(payload.get("locked", False)),
                        "attrs": {},
                    },
                )
                # DeviceName 可能已由后续补充；保留已有非空值。
                name = _parse_device_name(attrs.get("DeviceName"))
                if name and not entry["device_name"]:
                    entry["device_name"] = name
                entry["locked"] = bool(payload.get("locked", False))

            elif rtype == "ATTR" and isinstance(payload, dict):
                parent = payload.get("parentId")
                key = payload.get("key")
                value = payload.get("value")
                if isinstance(parent, str) and parent in components and isinstance(key, str):
                    norm = _norm_key(key)
                    if norm in _ATTR_KEYS:
                        components[parent]["attrs"][_ATTR_KEYS[norm]] = value

            elif rtype == "PAD_NET":
                parsed = _parse_pad_net_id(header)
                if parsed is None:
                    continue
                cid, pad_num = parsed
                net = (payload or {}).get("padNet")
                if net is None:
                    net = ""
                pads.setdefault(cid, {})[pad_num] = str(net)

            elif rtype == "POLY" and isinstance(payload, dict):
                poly_type = payload.get("polyType")
                layer_id = payload.get("layerId")
                if poly_type == "BOARD_OUTLINE" or layer_id == 11:
                    size = _board_size_from_path(payload.get("path"))
                    if size is not None:
                        board_size = size

    return {"components": components, "pads": pads, "board_size": board_size}


# ---------------------------------------------------------------------------
# .esch2 解析
# ---------------------------------------------------------------------------


def _parse_esch2(paths: Iterable[Path]) -> dict[str, Any]:
    """解析所有 ``.esch2``，返回器件实例、器件级引脚名与封装名。

    原理图文件由多个 ``DOCHEAD`` 段串联而成：先有 ``SYMBOL`` / ``DEVICE`` /
    ``FOOTPRINT`` 库段，最后是 ``SCH_PAGE`` 页面段（含放置的 ``COMPONENT``）。
    """
    components: dict[str, dict[str, Any]] = {}
    symbol_pins: dict[str, dict[str, str]] = {}
    device_symbol: dict[str, str] = {}  # device_name -> symbol uuid
    device_footprint: dict[str, str] = {}  # device_name -> footprint name

    def _finalize_symbol(
        symbol_uuid: str | None,
        pin_attrs: dict[str, dict[str, str]],
        symbol_pins: dict[str, dict[str, str]],
    ) -> None:
        if not symbol_uuid or not pin_attrs:
            return
        mapping: dict[str, str] = {}
        for attrs in pin_attrs.values():
            num = attrs.get("Pin Number")
            name = attrs.get("Pin Name")
            if num is not None and name is not None:
                mapping[num] = name
        if mapping:
            symbol_pins.setdefault(symbol_uuid, {}).update(mapping)

    for path in paths:
        current_doc = ("", "")
        symbol_uuid: str | None = None
        pin_attrs: dict[str, dict[str, str]] = {}
        pin_ids: set[str] = set()

        for header, payload in _iter_records(path):
            rtype = header.get("type")

            if rtype == "DOCHEAD" and isinstance(payload, dict):
                # 离开上一个 SYMBOL 段时先固化其引脚映射。
                _finalize_symbol(symbol_uuid, pin_attrs, symbol_pins)
                current_doc = (str(payload.get("docType") or ""), str(payload.get("uuid") or ""))
                if current_doc[0] == "SYMBOL":
                    symbol_uuid = current_doc[1]
                else:
                    symbol_uuid = None
                pin_attrs = {}
                pin_ids = set()
                continue

            doc_type = current_doc[0]

            if doc_type == "SYMBOL" and rtype == "PIN":
                pin_id = header.get("id")
                if isinstance(pin_id, str):
                    pin_ids.add(pin_id)

            elif doc_type == "SYMBOL" and rtype == "ATTR" and isinstance(payload, dict):
                parent = payload.get("parentId")
                key = payload.get("key")
                value = payload.get("value")
                if isinstance(parent, str) and parent in pin_ids and key in ("Pin Number", "Pin Name"):
                    pin_attrs.setdefault(parent, {})[str(key)] = "" if value is None else str(value)

            elif doc_type == "DEVICE" and rtype == "META" and isinstance(payload, dict):
                attrs = payload.get("attributes") or {}
                if isinstance(attrs, dict):
                    name = _parse_device_name(attrs.get("Name") or payload.get("title") or attrs.get("title"))
                    sym = attrs.get("Symbol")
                    fp_name = attrs.get("FootprintName")
                    if name:
                        if isinstance(sym, str) and sym:
                            device_symbol[name] = sym
                        fp = _parse_device_name(fp_name)
                        if fp:
                            device_footprint[name] = fp

            elif doc_type == "SCH_PAGE" and rtype == "COMPONENT" and isinstance(header.get("id"), str):
                comp_id = str(header.get("id"))
                attrs = payload.get("attrs") or {}
                entry = components.setdefault(
                    comp_id,
                    {
                        "device_name": _parse_device_name(attrs.get("DeviceName")),
                        "attrs": {},
                    },
                )
                name = _parse_device_name(attrs.get("DeviceName"))
                if name and not entry["device_name"]:
                    entry["device_name"] = name
                fp = _parse_device_name(attrs.get("FootprintName"))
                if fp:
                    entry["attrs"]["footprint_name"] = fp

            elif doc_type == "SCH_PAGE" and rtype == "ATTR" and isinstance(payload, dict):
                parent = payload.get("parentId")
                key = payload.get("key")
                value = payload.get("value")
                if isinstance(parent, str) and parent in components and isinstance(key, str):
                    norm = _norm_key(key)
                    if norm in _ATTR_KEYS:
                        components[parent]["attrs"][_ATTR_KEYS[norm]] = value

        # 文件结束前固化最后一段 symbol 的引脚映射（若仍处于 SYMBOL 段）。
        _finalize_symbol(symbol_uuid, pin_attrs, symbol_pins)

    # device_name -> {pin_number -> pin_name}
    device_pins: dict[str, dict[str, str]] = {}
    for device_name, sym in device_symbol.items():
        pins = symbol_pins.get(sym)
        if pins:
            device_pins[device_name] = dict(pins)

    return {
        "components": components,
        "device_pins": device_pins,
        "device_footprint": device_footprint,
    }


# ---------------------------------------------------------------------------
# 元数据（netlist / BOM / build-report / design）补充
# ---------------------------------------------------------------------------


def _version_tag(name: str) -> str | None:
    """提取名称中的版本号（如 ``v1`` / ``v2``），用于隔离同级目录下的多版本工程文件。"""
    m = re.search(r"(?:^|[_\W])[vV](\d+)(?:$|[_\W])", name)
    return m.group(1) if m else None


def _matches_project_version(file_name: str, proj_version: str | None) -> bool:
    if proj_version is None:
        return True
    file_ver = _version_tag(file_name)
    return file_ver is None or file_ver == proj_version


def _collect_candidate_files(project_dir: Path) -> list[Path]:
    """仅在工程目录及其直接父目录（同级案例目录）收集匹配版本的候选元数据文件。"""
    files: list[Path] = []
    seen: set[Path] = set()
    resolved = project_dir.resolve()
    proj_ver = _version_tag(resolved.name)
    for directory in (resolved, resolved.parent):
        if directory in seen:
            continue
        seen.add(directory)
        try:
            for p in sorted(directory.iterdir()):
                if p.is_file() and (directory == resolved or _matches_project_version(p.name, proj_ver)):
                    files.append(p)
        except OSError:
            pass
    return files


def _pick_design_files(files: list[Path], project_dir: Path) -> list[Path]:
    """按工程目录版本号（如 ``v2``）优先选择对应的 ``*_design.json``。"""
    designs = [
        f for f in files
        if f.suffix.lower() == ".json" and "_design.json" in f.name.lower()
    ]
    if not designs:
        return []
    m = re.search(r"\b[vV](\d+)", project_dir.name)
    if not m:
        return designs
    ver = m.group(1)
    preferred = [f for f in designs if re.search(rf"[vV]{ver}(?:_|\b|\.)", f.name)]
    return preferred or designs


def _load_netlist(path: Path | None) -> dict[str, dict[str, Any]]:
    """读取 netlist：parts[].ref/name/device/footprint/pins（pin_number -> net）。"""
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for part in data.get("parts", []):
        if not isinstance(part, dict):
            continue
        ref = str(part.get("ref") or part.get("id") or "").strip()
        if not ref:
            continue
        pins = part.get("pins") or {}
        net_pins = {str(k): str(v) for k, v in pins.items()} if isinstance(pins, dict) else {}
        out[ref] = {
            "name": str(part.get("name") or part.get("device") or ""),
            "footprint": str(part.get("footprint") or ""),
            "pins": net_pins,
        }
    return out


def _load_metadata(
    project_dir: Path,
    netlist_json: str | Path | None,
    metadata_path: str | Path | None,
    auto_discover: bool,
) -> dict[str, Any]:
    """聚合元数据，返回 ``values`` / ``footprints`` / ``net_pins`` 三张补表。"""
    values: dict[str, str] = {}
    footprints: dict[str, str] = {}
    net_pins: dict[str, dict[str, str]] = {}

    files: list[Path] = []
    if metadata_path is not None:
        mp = Path(metadata_path)
        if mp.is_file():
            files.append(mp)
        elif mp.is_dir():
            files.extend(p for p in mp.iterdir() if p.is_file())
    if auto_discover:
        files.extend(_collect_candidate_files(project_dir))

    # 1) netlist：补 footprint 与 pin_number -> net。
    nl_path: Path | None = Path(netlist_json) if netlist_json is not None else None
    if nl_path is None and auto_discover:
        nl = [f for f in files if f.suffix.lower() == ".json" and "netlist" in f.name.lower()]
        if nl:
            nl_path = nl[0]
    for ref, info in _load_netlist(nl_path).items():
        if info.get("footprint"):
            footprints.setdefault(ref, info["footprint"])
        if info.get("pins"):
            net_pins.setdefault(ref, info["pins"])

    # 2) BOM CSV（Designator,Value,Device,Footprint,...）。
    bom_files = [f for f in files if f.suffix.lower() == ".csv" and "bom" in f.name.lower()]
    for bf in bom_files:
        try:
            with bf.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.reader(fh)
                header_row: list[str] | None = None
                for row in reader:
                    if not row:
                        continue
                    if header_row is None:
                        header_row = [c.strip().lower() for c in row]
                        continue
                    if len(row) < 2:
                        continue
                    try:
                        col = {h: i for i, h in enumerate(header_row)}
                        ref = row[col["designator"]].strip() if "designator" in col else ""
                        value = row[col["value"]].strip() if "value" in col else ""
                        fp = row[col["footprint"]].strip() if "footprint" in col else ""
                    except (IndexError, ValueError):
                        continue
                    if ref:
                        if value:
                            values.setdefault(ref, value)
                        if fp:
                            footprints.setdefault(ref, fp)
        except OSError:
            continue

    # 3) build report JSON：bom[].ref/value/footprint。
    for bf in [f for f in files if f.suffix.lower() == ".json" and "build_report" in f.name.lower()]:
        try:
            data = json.loads(bf.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError, TypeError):
            continue
        for item in data.get("bom", []):
            if not isinstance(item, dict):
                continue
            ref = str(item.get("ref") or "").strip()
            if not ref:
                continue
            if item.get("value"):
                values.setdefault(ref, str(item["value"]))
            if item.get("footprint"):
                footprints.setdefault(ref, str(item["footprint"]))

    # 4) design JSON：parts[].id/value/footprint/pins。
    for df in _pick_design_files(files, project_dir):
        try:
            data = json.loads(df.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError, TypeError):
            continue
        for part in data.get("parts", []):
            if not isinstance(part, dict):
                continue
            ref = str(part.get("id") or part.get("ref") or "").strip()
            if not ref:
                continue
            if part.get("value"):
                values.setdefault(ref, str(part["value"]))
            fp = part.get("footprint")
            if isinstance(fp, str) and fp:
                footprints.setdefault(ref, fp)
            elif isinstance(fp, dict) and fp.get("name"):
                footprints.setdefault(ref, str(fp["name"]))
            pins = part.get("pins")
            if isinstance(pins, dict):
                net_pins.setdefault(ref, {str(k): str(v) for k, v in pins.items()})

    return {"values": values, "footprints": footprints, "net_pins": net_pins}


# ---------------------------------------------------------------------------
# 类别与电气参数识别
# ---------------------------------------------------------------------------


def _parse_rated_voltage(value: Any) -> float | None:
    """从 ``"10uF/16V"`` 这类阻容值中解析额定耐压（V）。"""
    if value is None or isinstance(value, bool):
        return None
    s = str(value).strip()
    for part in re.split(r"[/\s]+", s):
        v = parse_voltage(part)
        if v is not None:
            return float(v)
    return None


def _derive_net_voltage(name: str | None) -> float | None:
    """按网络名确定性推导电压，失败时回退到通用电压解析。"""
    if name is None:
        return None
    n = str(name).strip()
    if not n:
        return None
    upper = n.upper()
    if upper in _NET_VOLTAGE_EXACT:
        return _NET_VOLTAGE_EXACT[upper]
    if is_ground_net(n):
        return 0.0
    return parse_voltage(n)


_I2C_NET_RE = re.compile(r"(?:^|[_\W])(?:SDA|SCL)\d*(?:$|[_\W])")
_USB_C_EXCLUDED_CATEGORIES = {"pd_controller", "ic", "mcu", "pmic", "esd", "tvs"}


def _classify(device_name: str, refdes: str, value: str, pin_names: Iterable[str]) -> str:
    """按名称 / 位号 / 引脚判定器件类别。"""
    name = (device_name or "").strip().upper()
    ref = (refdes or "").strip().upper()
    val = (value or "").strip().upper()
    combined = f"{name} {ref} {val}"
    pins = {p.strip().upper() for p in pin_names}

    if any(k in combined for k in ("USB_C", "TYPE-C", "TYPE_C", "USBC", "TYPEC")):
        return "usb_c"
    if not _ref_matches(ref, "U") and ("CC1" in pins or "CC2" in pins):
        return "usb_c"
    if any(k in combined for k in ("AMS1117", "ME6211", "HT7333", "TLV755", "SGM2036", "LDO")):
        return "ldo"
    if "NE555" in combined:
        return "timer"
    if any(k in combined for k in ("STM32", "ESP32", "CH32")):
        return "mcu"
    if any(k in name for k in _DEVICE_NAME_HINTS) or any(_I2C_NET_RE.search(p) for p in pins):
        return "i2c_device"
    if _ref_matches(ref, "C") or name == "CAP" or "CAPACITOR" in name:
        return "capacitor"
    if _ref_matches(ref, "R") or name == "RES" or "RESISTOR" in name:
        return "resistor"
    return ""


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def extract_semantic_graph_from_eprj3(
    project_dir: str | Path,
    netlist_json: str | Path | None = None,
    metadata_path: str | Path | None = None,
    auto_discover_metadata: bool = True,
) -> HardwareSemanticGraph:
    """从真实 ``.eprj3`` 工程目录提取 :class:`HardwareSemanticGraph`。

    Args:
        project_dir: ``.eprj3`` 工程目录路径。
        netlist_json: 可选的网表 JSON 路径（含 ``parts`` 与 ``nets``）。
        metadata_path: 可选的元数据文件或目录。
        auto_discover_metadata: 是否自动在工程目录及同级父目录查找
            ``*_bom.csv`` / ``*_build_report.json`` / ``v*_design.json``。
    """
    project_dir = Path(project_dir)
    if not project_dir.is_dir():
        raise NotADirectoryError(f"工程目录不存在：{project_dir}")

    pcb_files = sorted(project_dir.rglob("*.epcb2"))
    sch_files = sorted(project_dir.rglob("*.esch2"))

    pcb = _parse_epcb2(pcb_files)
    sch = _parse_esch2(sch_files)
    meta = _load_metadata(project_dir, netlist_json, metadata_path, auto_discover_metadata)

    # 工程名：优先 .eprj3 内的 name。
    project_name = project_dir.name
    for eprj in sorted(project_dir.glob("*.eprj3")):
        try:
            data = json.loads(eprj.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("name"):
            project_name = str(data["name"])
            break

    device_pins = sch["device_pins"]
    device_footprint = sch["device_footprint"]

    # 以 refdes（Designator）为键合并 PCB 与原理图器件。
    merged: dict[str, dict[str, Any]] = {}
    for comp_id, info in pcb["components"].items():
        attrs = info.get("attrs", {})
        ref = str(attrs.get("designator") or "").strip()
        if not ref:
            continue
        e = merged.setdefault(ref, {
            "device_name": info.get("device_name", ""),
            "locked": info.get("locked", False),
            "value": "",
            "part_number": "",
            "footprint": "",
            "pads": dict(pcb["pads"].get(comp_id, {})),
        })
        e["locked"] = e["locked"] or bool(info.get("locked", False))
        if info.get("device_name") and not e["device_name"]:
            e["device_name"] = info["device_name"]
        if attrs.get("value"):
            e["value"] = str(attrs["value"])
        if attrs.get("part_number"):
            e["part_number"] = str(attrs["part_number"])
        if attrs.get("manufacturer_part"):
            e["part_number"] = e["part_number"] or str(attrs["manufacturer_part"])

    for comp_id, info in sch["components"].items():
        attrs = info.get("attrs", {})
        ref = str(attrs.get("designator") or "").strip()
        if not ref:
            continue
        e = merged.setdefault(ref, {
            "device_name": info.get("device_name", ""),
            "locked": False,
            "value": "",
            "part_number": "",
            "footprint": "",
            "pads": {},
        })
        if info.get("device_name") and not e["device_name"]:
            e["device_name"] = info["device_name"]
        if attrs.get("value"):
            e["value"] = str(attrs["value"])
        if attrs.get("part_number"):
            e["part_number"] = str(attrs["part_number"])
        if attrs.get("manufacturer_part"):
            e["part_number"] = e["part_number"] or str(attrs["manufacturer_part"])
        if attrs.get("footprint_name"):
            e["footprint"] = str(attrs["footprint_name"])

    # 元数据补充：value / footprint / 引脚网络（缺省时）。
    for ref in merged:
        e = merged[ref]
        if not e["value"] and ref in meta["values"]:
            e["value"] = meta["values"][ref]
        if not e["footprint"] and ref in meta["footprints"]:
            e["footprint"] = meta["footprints"][ref]
        if not e["footprint"] and e["device_name"] in device_footprint:
            e["footprint"] = device_footprint[e["device_name"]]
        if ref in meta["net_pins"]:
            for pad_num, net in meta["net_pins"][ref].items():
                e["pads"].setdefault(pad_num, net)

    # 构建组件与网络。
    components: dict[str, ComponentNode] = {}
    nets: dict[str, NetEdge] = {}

    for ref, e in merged.items():
        device_name = e["device_name"]
        value = e["value"]
        pin_map = device_pins.get(device_name, {})
        pins: dict[str, str] = {}
        for pad_num, net in sorted(e["pads"].items()):
            if net is None:
                net = ""
            pin_name = pin_map.get(pad_num, pad_num)
            pins[pin_name] = str(net)

        category = _classify(device_name, ref, value, pins.keys())
        node = ComponentNode(
            refdes=ref,
            name=device_name or ref,
            value=value,
            part_number=e["part_number"],
            footprint=e["footprint"],
            category=category,
            locked=bool(e["locked"]),
            pins=pins,
            attributes={
                "device_name": device_name,
                "source_ref": ref,
            },
        )
        if category == "capacitor":
            node.rated_voltage = _parse_rated_voltage(value)
        elif category == "timer":
            node.voltage_domain = "5.0V"
        elif category == "mcu":
            node.voltage_domain = "3.3V"
        components[ref] = node

        for net in pins.values():
            if net and net not in nets:
                nets[net] = NetEdge(name=net)

    for name, net in nets.items():
        net.voltage = _derive_net_voltage(name)
        nm = name.upper()
        if _I2C_NET_RE.search(nm):
            net.bus_type = "I2C"

    constraints = BoardConstraints(
        outline_locked=pcb["board_size"] is not None,
        board_size_mm=pcb["board_size"],
        locked_components=sorted(r for r, c in components.items() if c.locked),
        locked_nets=[],
    )

    graph = HardwareSemanticGraph(
        project_name=project_name,
        components=components,
        nets=nets,
        constraints=constraints,
    )
    graph.rebuild_net_endpoints()
    return graph
