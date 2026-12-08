import hashlib
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import navigation
import utils

MAX_DEPTH = 50
SKIP_DIRS = {"$recycle.bin", "system volume information"}
READONLY, HIDDEN, SYSTEM, REPARSE  = 0x1, 0x2, 0x4, 0x400


def _attrs(path: str) -> int:
    try:
        return os.lstat(path).st_file_attributes
    except OSError:
        return 0
def _walk(path: str, depth: int = 0) -> list:
    result = []
    if depth > MAX_DEPTH:
        return result
    ok, items = navigation.list_directory(path)
    if not ok:
        return result
    for item in items:
        full = os.path.join(path, item["name"])
        if item["type"] in ("directory"):
            if os.path.islink(full) or _attrs(full) & REPARSE:
                continue
            result.append(("dir", full, item))
            result += _walk(full, depth + 1)
        else:
            result.append(("file", full, item))
    return result


def count_files(path: str) -> Tuple[bool, int]:
    if not navigation.list_directory(path)[0]:
        return False, 0
    return True, sum(1 for kind, _, _ in _walk(path) if kind == "file")


def count_bytes(path: str) -> Tuple[bool, int]:
    if not navigation.list_directory(path)[0]:
        return False, 0
    return True, sum(i.get("size", 0) for k, _, i in _walk(path)
                     if k == "file")

def analyze_windows_file_types(
        path: str) -> Tuple[bool, Dict[str, Dict[str, Any]]]:
    if not navigation.list_directory(path)[0]:
        return False, {}
    stats = {}
    for kind, _, item in _walk(path):
        if kind == "file":
            ext = os.path.splitext(item["name"])[1].lower()
            if ext not in stats:
                stats[ext] = {"count": 0, "total_size": 0}
            stats[ext]["count"] += 1
            stats[ext]["total_size"] += item.get("size", 0)
    return True, stats

def get_windows_file_attributes_stats(path: str) -> Dict[str, int]:
    res = {"hidden": 0, "system": 0, "readonly": 0}
    for _, full, item in _walk(path):
        attrs = _attrs(full)
        res["hidden"] += bool(item.get("hidden"))
        res["system"] += bool(attrs & SYSTEM)
        res["readonly"] += bool(attrs & READONLY)
    return res

def show_windows_directory_stats(path: str) -> bool:
    ok, files = count_files(path)
    if not ok:
        print(f"Не удалось прочитать: {path}")
        return False
    _, total = count_bytes(path)
    _, types = analyze_windows_file_types(path)
    attrs = get_windows_file_attributes_stats(path)

    dirs = 0
    big = []
    for kind, full, item in _walk(path):
        if kind == "dir":
            dirs += 1
        else:
            big.append((item.get("size", 0), full))
    big.sort(reverse=True)

    print(f"Файлов: {files}, папок: {dirs}")
    print(f"Размер: {utils.format_size(total)}")

    print("Типы файлов (топ-5 по размеру):")
    rows = []
    for ext, data in types.items():
        rows.append((data["total_size"], ext, data["count"]))
    rows.sort(reverse=True)
    for size, ext, count in rows[:5]:
        print(f"  {ext}: {count} шт., {utils.format_size(size)}")

    print("Атрибуты:", attrs)

    print("Крупнейшие файлы:")
    for size, full in big[:5]:
        print(f"  {utils.format_size(size)}  {full}")
    return True


HASH_CACHE: Dict[str, str] = {}


def _file_hash(path: str) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as file:
        block = file.read(65536)
        while block:
            sha.update(block)
            block = file.read(65536)
    return sha.hexdigest()


def find_duplicate_files_recursive(
        path, checksum_func = None,
        visited = None) -> Dict[str, List[str]]:
    if checksum_func is None:
        checksum_func = _file_hash
    if visited is None:
        visited = set()
    by_size = {}
    for kind, full, item in _walk(path):
        if kind != "file" or full in visited:
            continue
        if _attrs(full) & SYSTEM:
            continue
        visited.add(full)
        size = item.get("size", 0)
        if size > 0:
            if size not in by_size:
                by_size[size] = []
            by_size[size].append(full)
    groups = {}
    try:
        for size, files in by_size.items():
            if len(files) < 2:
                continue
            for file_path in files:
                if file_path not in HASH_CACHE:
                    try:
                        HASH_CACHE[file_path] = checksum_func(file_path)
                    except OSError:
                        continue
                digest = HASH_CACHE[file_path]
                if digest not in groups:
                    groups[digest] = []
                groups[digest].append(file_path)
    except KeyboardInterrupt:
        print("Поиск прерван, показан частичный результат")
    result = {}
    for digest, files in groups.items():
        if len(files) > 1:
            result[digest] = files
    return result

SECONDS_IN_DAY = 86400


def _collect_growth(path: str, days_back: int, now: float,
                    data: Dict[str, List[int]], depth: int) -> List[int]:
    days = [0] * (days_back + 1)
    if depth > MAX_DEPTH:
        return days
    ok, items = navigation.list_directory(path)
    if not ok:
        return days
    for item in items:
        full = os.path.join(path, item["name"])
        if os.path.isdir(item):
            if os.path.islink(full):
                continue
            sub = _collect_growth(full, days_back, now, data, depth + 1)
            for i in range(len(days)):
                days[i] += sub[i]
        else:
            try:
                changed = os.stat(full).st_mtime
            except OSError:
                continue
            age = int((now - changed) // SECONDS_IN_DAY)
            if 0 <= age <= days_back:
                days[days_back - age] += item.get("size", 0)
    data[path] = days
    return days


def _slope(values: List[float]) -> float:
    n = len(values)
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    top = 0.0
    bottom = 0.0
    for i in range(n):
        top += (i - mean_x) * (values[i] - mean_y)
        bottom += (i - mean_x) ** 2
    if bottom == 0:
        return 0.0
    return top / bottom


def predict_storage_growth_recursive(
        path: str, days_back: int = 30,
        growth_data: Optional[Dict[str, List]] = None) -> Dict[str, float]:
    if growth_data is None:
        growth_data = {}
    try:
        _collect_growth(path, days_back, time.time(), growth_data, 0)
    except KeyboardInterrupt:
        print("Анализ прерван, показан частичный результат")

    rates = {}
    for folder, days in growth_data.items():
        total = 0
        cumulative = []
        for day_bytes in days:
            total += day_bytes
            cumulative.append(total / 1048576)
        rates[folder] = _slope(cumulative)

    pairs = sorted(rates.items(), key=lambda pair: pair[1], reverse=True)
    return dict(pairs)


def find_growth_hotspots(rates: Dict[str, float],
                         limit: int = 3) -> List[Tuple[str, float]]:
    hot = []
    for folder, rate in rates.items():
        if rate > 0:
            hot.append((folder, rate))
    return hot[:limit]
