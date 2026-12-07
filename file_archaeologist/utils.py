import os
import platform
from pathlib import Path
from typing import List, Tuple, Union
from typing import Any, Dict

PathString = Union[str, Path]

FORBIDDEN_CHARS = '/:*?"<>|'
MAX_PATH = 260

FILE_ATTRIBUTE_HIDDEN = 0x02
FILE_ATTRIBUTE_SYSTEM = 0x04
MAX_RECURSION_DEPTH = 64        # предел глубины рекурсии: защита стека
FILE_ATTRIBUTE_READONLY = 0x01  # атрибут "только для чтения"


def is_windows_os() -> bool:
    """Check that the program is running on Windows."""
    return platform.system() == "Windows"


def _add_long_prefix(path: str) -> str:
    """Adds \\\\?\\ to paths that are 260 characters or longer (UNC: \\\\?\\UNC\\)."""
    prefix = "\\\\?\\"
    if path.startswith(prefix) or not is_windows_os():
        return path
    full = os.path.abspath(path)
    if len(full) < MAX_PATH:
        return full
    if full.startswith("\\\\"):
        return prefix + "UNC\\" + full[2:]
    return prefix + full


def _split_prefix(path: str) -> Tuple[str, str]:
    """Separates the long-path prefix: (prefix, remainder)."""
    for prefix in ("\\\\?\\UNC\\", "\\\\?\\"):
        if path.startswith(prefix):
            return prefix, path[len(prefix):]
    return "", path


def validate_windows_path(path: PathString) -> Tuple[bool, str]:
    """Path validation: characters, length, existence."""
    path_str = str(path)
    if not path_str.strip():
        return False, "Пустой путь"

    prefix, body = _split_prefix(path_str)
    if not prefix and len(path_str) > MAX_PATH:
        return False, f"Путь длиннее {MAX_PATH} символов"

    _, tail = os.path.splitdrive(body)
    bad_chars = sorted({char for char in tail if char in FORBIDDEN_CHARS})
    if bad_chars:
        return False, f"Запрещённые символы: {' '.join(bad_chars)}"

    if not os.path.exists(_add_long_prefix(path_str)):
        return False, "Путь не существует"
    return True, ""


def format_size(size_bytes: int) -> str:
    """Size formatting: 1024 -> '1.0 KB', 1500000 -> '1.4 MB'."""
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            if unit == "B":
                return f"{size:.0f} B"
            else:
                return f"{size:.1f} {unit}"
        size = size / 1024
    return f"{size:.1f} TB"


def get_parent_path(path: PathString) -> str:
    """Directory parent: C:\\ -> C:\\, C:\\Users -> C:\\."""
    norm = os.path.normpath(str(path))
    drive, tail = os.path.splitdrive(norm)
    if drive and tail in ("", "\\"):
        return drive + "\\"
    return os.path.dirname(norm) or norm


def safe_windows_listdir(path: PathString) -> List[str]:
    """Directory contents; returns an empty list in the event of any error."""
    try:
        return os.listdir(_add_long_prefix(str(path)))
    except PermissionError:  # отказано в доступе
        return []
    except FileNotFoundError:  # каталога нет
        return []
    except OSError:  # длинные пути и прочие ошибки Windows
        return []


def get_file_attributes(path: PathString) -> int:
    """Windows attributes mask (0 on error)."""
    try:
        info = os.lstat(_add_long_prefix(str(path)))
    except OSError:
        return 0
    return getattr(info, "st_file_attributes", 0)



def is_hidden_windows_file(path: PathString) -> bool:
    """Does the file have the FILE_ATTRIBUTE_HIDDEN attribute?"""
    return bool(get_file_attributes(path) & FILE_ATTRIBUTE_HIDDEN)

#------------------------ 2 STEP --------------------------


def _is_link_or_junction(path: str) -> bool:
    """Checks whether a folder is a link (a symbolic link or a junction)."""
    try:
        return os.path.islink(path) or os.path.isjunction(path) # проверка на symlink или junction
    except OSError: # если ошибка
        return False


def validate_windows_path_recursive(path: PathString,
                                    depth: int = 0) -> Tuple[bool, List[str]]:
    """Checks the path and all its parent paths for forbidden characters."""
    if depth > MAX_RECURSION_DEPTH:
        return False, ["Превышена глубина рекурсии"]
    if not str(path).strip():
        return False, ["Пустой путь"]

    path_str = os.path.normpath(str(path))
    _, tail = os.path.splitdrive(path_str)
    name = os.path.basename(tail)

    problems: List[str] = []
    bad_chars = []
    for char in name:
        if char in FORBIDDEN_CHARS and char not in bad_chars:
            bad_chars.append(char)
    bad_chars.sort()
    if bad_chars:
        problems.append(
            f"{path_str}: запрещённые символы {' '.join(bad_chars)}")

    parent = get_parent_path(path_str)
    if parent != path_str:
        _, parent_problems = validate_windows_path_recursive(parent, depth + 1)
        problems.extend(parent_problems)

    return not problems, problems


def collect_windows_metadata_recursive(path: PathString, max_depth: int = 10,
                                       depth: int = 0) -> Dict[str, Any]:
    """Collects directory metadata: the tree structure, attributes, and file types."""
    path_str = str(path)
    node: Dict[str, Any] = {
        "name": os.path.basename(path_str) or path_str,
        "path": path_str,
        "depth": depth,
        "attributes": {"hidden": 0, "system": 0, "readonly": 0},
        "types": {},
        "children": [],
    }

    for name in safe_windows_listdir(path_str):
        full_path = os.path.join(path_str, name)

        if os.path.isdir(full_path):
            can_go = (depth < max_depth
                      and not _is_link_or_junction(full_path))
            if can_go:
                node["children"].append(collect_windows_metadata_recursive(
                    full_path, max_depth, depth + 1))
        else:
            attributes = get_file_attributes(full_path)
            if attributes & FILE_ATTRIBUTE_HIDDEN:
                node["attributes"]["hidden"] += 1
            if attributes & FILE_ATTRIBUTE_SYSTEM:
                node["attributes"]["system"] += 1
            if attributes & FILE_ATTRIBUTE_READONLY:
                node["attributes"]["readonly"] += 1

            extension = os.path.splitext(name)[1].lower()
            if extension == "":
                extension = "(без расширения)"
            if extension not in node["types"]:
                node["types"][extension] = {"count": 0, "size": 0}
            try:
                size = os.path.getsize(full_path)
            except OSError:
                size = 0
            node["types"][extension]["count"] += 1
            node["types"][extension]["size"] += size
    return node


def resolve_long_paths_recursive(path: PathString, prefix: str = "\\\\?\\",
                                 depth: int = 0) -> str:
    """Adds \\\\?\\ to long paths (for network paths: \\\\?\\UNC\\)."""
    path_str = str(path)
    if path_str.startswith(prefix) or not is_windows_os():
        return path_str

    full = os.path.abspath(path_str)
    parent = get_parent_path(full)
    if parent != full and depth < MAX_RECURSION_DEPTH:
        parent_path = resolve_long_paths_recursive(parent, prefix, depth + 1)
        full = os.path.join(parent_path, os.path.basename(full))
    if depth > 0 or len(full) < MAX_PATH:
        return full
    if full.startswith("\\\\"):
        return prefix + "UNC\\" + full[2:]
    return prefix + full









'''
Пример результата для папки docs (в ней три файла, подпапок нет): 2 ФУУУУУУУУУУНКЦИЯ
{
    "name": "docs",
    "path": "C:\\test_data\\docs",
    "depth": 0,
    "attributes": {"hidden": 0, "system": 0, "readonly": 0},
    "types": {".docx": {"count": 1, "size": 20480},
              ".txt": {"count": 2, "size": 1324}},
    "children": []
}
'''