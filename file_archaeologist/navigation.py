import os
import string
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple, Generator
import utils
import fnmatch
from utils import PathString
MAX_RECURSION_DEPTH = 50

def get_current_drive() -> str:
    """The current drive, for example 'C:'."""
    drive, _ = os.path.splitdrive(os.getcwd())
    return drive


def list_available_drives() -> List[str]:
    """Available drives: ['C:', 'D:', ...]."""
    drives = []
    for letter in string.ascii_uppercase:
        if os.path.exists(f"{letter}:\\"):
            drives.append(f"{letter}:")
    return drives


def is_root_path(path: str) -> bool:
    """True if the path is the root of a drive (the parent of the root is the root itself)."""
    return os.path.normpath(path) == utils.get_parent_path(path)


def list_directory(path: str) -> Tuple[bool, List[Dict[str, Any]]]:
    """Catalog contents: (True, items) or (False, [])."""
    is_valid, _ = utils.validate_windows_path(path)
    if not is_valid or not os.path.isdir(path):
        return False, []

    items: List[Dict[str, Any]] = []
    for name in utils.safe_windows_listdir(path):
        full_path = os.path.join(path, name)
        try:
            info = os.stat(full_path)
        except OSError:
            continue
        is_dir = os.path.isdir(full_path)
        attributes = utils.get_file_attributes(full_path)
        items.append({
            "name": name,
            "type": "directory" if is_dir else "file",
            "size": 0 if is_dir else info.st_size,
            "modified": datetime.fromtimestamp(
                info.st_mtime).strftime("%Y-%m-%d"),
            "hidden": utils.is_hidden_windows_file(full_path),
            "system": bool(attributes & utils.FILE_ATTRIBUTE_SYSTEM),
        })


    items.sort(key=lambda item: (item["type"] != "directory",
                                 item["name"].lower()))
    return True, items


def format_directory_output(items: List[Dict[str, Any]],
                            current_path: str = "") -> None:
    """Table of contents; at the root of the drive, it displays a list of drives."""
    if current_path and is_root_path(current_path):
        print("Диски: " + " ".join(list_available_drives()))
    if not items:
        print("(каталог пуст)")
        return

    print(f"{'Тип':<6}{'Имя':<40}{'Размер':>10}  {'Изменён':<11}Атр")
    dirs = 0 # счетчик папок
    for item in items:
        if item["type"] == "directory":
            kind = "<DIR>"
            size = ""
            dirs += 1
        else:
            kind = "FILE"
            size = utils.format_size(item["size"])
        attrs = "H" if item["hidden"] else "-"
        attrs += "S" if item["system"] else "-"
        name = item["name"]
        if len(name) > 38:
            name = name[:35] + "..."
        print(f"{kind:<6}{name:<40}{size:>10}  {item['modified']:<11}{attrs}")
    print(f"Папок: {dirs}, файлов: {len(items) - dirs}")
    print("Атр: H - скрытый, S - системный")


def move_up(current_path: str) -> str:
    """Parent directory; when at the root of the drive, we remain where we are."""
    parent = utils.get_parent_path(current_path)
    is_valid, _ = utils.validate_windows_path(parent)
    if is_valid:
        return parent
    return current_path


def move_down(current_path: str, target_dir: str) -> Tuple[bool, str]:
    """Switching to a subdirectory: (True, new path) or (False, current path)."""
    target = target_dir.strip()
    if not target:
        return False, current_path


    real_name = ""
    for name in utils.safe_windows_listdir(current_path):
        if name.lower() == target.lower():
            real_name = name
            break
    if not real_name:
        return False, current_path

    new_path = os.path.join(current_path, real_name)
    is_valid, _ = utils.validate_windows_path(new_path)
    if not is_valid or not os.path.isdir(new_path):
        return False, current_path
    return True, new_path


def get_windows_special_folders() -> Dict[str, str]:
    """Paths to the user's special folders (existing ones only)."""
    profile = os.environ.get("USERPROFILE", str(Path.home()))
    names = ("Desktop", "Documents", "Downloads",
             "Pictures", "Music", "Videos")
    folders = {"Home": profile}
    for name in names:
        folders[name] = os.path.join(profile, name)
    result = {}
    for name, path in folders.items():
        if os.path.isdir(path):
            result[name] = path
    return result


#------------------------ 2 STEP --------------------------


def _is_link_or_junction(path: str) -> bool:
    """Checks whether a folder is a link (a symlink or a junction)."""
    try:
        return os.path.islink(path) or os.path.isjunction(path)
    except OSError:
        return False


SKIP_DIRS = ("windows", "program files", "program files (x86)",
             "$recycle.bin", "system volume information")


def build_windows_tree_recursive(path: PathString, depth: int = 0,
                                 max_depth: int = 5) -> Dict[str, Any]:
    """Constructs a directory tree: name, type, and a list of nested elements."""
    path_str = str(path)
    name = os.path.basename(path_str)
    if name == "":
        name = path_str
    node: Dict[str, Any] = {"name": name, "type": "directory",
                            "children": []}

    if depth >= max_depth:
        return node

    ok, items = list_directory(path_str)
    if not ok:
        return node

    for item in items:
        full_path = os.path.join(path_str, item["name"])
        skip = (item["system"] or item["name"].lower() in SKIP_DIRS
                or _is_link_or_junction(full_path))
        if item["type"] == "file":
            node["children"].append({"name": item["name"], "type": "file"})
        elif skip:
            node["children"].append({"name": item["name"],
                                     "type": "directory", "children": []})
        else:
            node["children"].append(build_windows_tree_recursive(
                full_path, depth + 1, max_depth))
    return node


def print_windows_tree(node: Dict[str, Any], indent: int = 0) -> None:
    """Visualization: recursive printing of a tree with indentation."""
    if node["type"] == "directory":
        suffix = "\\"
    else:
        suffix = ""
    print("  " * indent + node["name"] + suffix)
    for child in node.get("children", []):
        print_windows_tree(child, indent + 1)


def recursive_path_explorer(start_path: str, history: List[str] = None
                            ) -> Generator[Tuple[str, List[str]], None, None]: # генератор выдаёт пары «строка и список строк». Два None значат, что в него ничего не отправляют и ничего не возвращают в конце.
    """Recursive folder traversal with a history of the path from the start to the current folder."""
    if history is None:
        history = []
    if start_path in history:
        return
    if len(history) > MAX_RECURSION_DEPTH:
        return

    ok, items = list_directory(start_path)
    if not ok:
        return

    history.append(start_path)
    yield start_path, list(history)

    for item in items:
        if item["type"] == "directory":
            full_path = os.path.join(start_path, item["name"])
            if not _is_link_or_junction(full_path):
                yield from recursive_path_explorer(full_path, history)

    history.pop()


def go_back(history: List[str]) -> str:
    """Step back: returns the previous path from the history."""
    if len(history) >= 2:
        return history[-2]
    if len(history) == 1:
        return history[0]
    return ""


def _get_item_type(path: str, is_dir: bool) -> str:
    """Item type: SYS, HIDDEN, DIR or FILE."""
    attrs = utils.get_file_attributes(path)
    if attrs & utils.FILE_ATTRIBUTE_SYSTEM:
        return "SYS"
    if attrs & utils.FILE_ATTRIBUTE_HIDDEN:
        return "HIDDEN"
    if is_dir:
        return "DIR"
    return "FILE"


def analyze_windows_structure_recursive(path: str, pattern: str = "*",
                                        level: int = 0
                                        ) -> List[Tuple[int, str, str]]:
    """Recursive analysis of directory structure with pattern-based filtering."""
    result: List[Tuple[int, str, str]] = []
    if level > MAX_RECURSION_DEPTH:
        return result

    is_dir = os.path.isdir(path)
    name = os.path.basename(path) or path
    if is_dir or fnmatch.fnmatch(name.lower(), pattern.lower()):
        result.append((level, _get_item_type(path, is_dir), path))

    if is_dir and not _is_link_or_junction(path):
        for child in sorted(utils.safe_windows_listdir(path)):
            result += analyze_windows_structure_recursive(
                os.path.join(path, child), pattern, level + 1)
    return result
