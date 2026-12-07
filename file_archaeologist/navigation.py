import os
import string
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple, Generator
import utils
import fnmatch
from utils import PathString
MAX_RECURSION_DEPTH = 50  # жёсткий предел глубины: защита от переполнения стека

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
    """Проверяет, является ли папка ссылкой (symlink или junction)."""
    try: # может случиться ошибка доступа
        return os.path.islink(path) or os.path.isjunction(path) # проверяем symlink или junction
    except OSError: # какая нибудь ошибка
        return False


SKIP_DIRS = ("windows", "program files", "program files (x86)",
             "$recycle.bin", "system volume information")


def build_windows_tree_recursive(path: PathString, depth: int = 0,
                                 max_depth: int = 5) -> Dict[str, Any]:
    """Строит дерево каталогов: имя, тип и список вложенных элементов.
    троит дерево папки в виде вложенных словарей. Пример результата для папки docs:

python
{"name": "docs", "type": "directory", "children": [
    {"name": "report.txt", "type": "file"},
    {"name": "notes.docx", "type": "file"}]}
    """
    path_str = str(path)
    name = os.path.basename(path_str) # последний элемент пути
    if name == "": # для диска
        name = path_str
    node: Dict[str, Any] = {"name": name, "type": "directory",
                            "children": []} # Заготовка узла: имя, тип «папка» и пустой список детей. Дети добавятся ниже

    if depth >= max_depth:  # глубже не идём
        return node # База рекурсии: если дошли до предела глубины, возвращаем узел без детей. Так рекурсия точно закончится. Пример: при max_depth=2 на глубине 2 папки показываются, но не раскрываются.

    ok, items = list_directory(path_str) # все ли хорошо и список словарей
    if not ok:  # каталог недоступен
        return node

    for item in items:
        full_path = os.path.join(path_str, item["name"]) # Склеиваем путь папки с именем элемента: C:\test_data и docs дают C:\test_data\docs.
        skip = (item["system"] or item["name"].lower() in SKIP_DIRS # если системный, в папках которые пропускаем или ссылка то значние True
                or _is_link_or_junction(full_path))
        if item["type"] == "file":
            node["children"].append({"name": item["name"], "type": "file"}) # Файл добавляем как лист дерева: у него только имя и тип, без children.
        elif skip:  # системную папку или ссылку не раскрываем
            node["children"].append({"name": item["name"],
                                     "type": "directory", "children": []}) # Системную папку или ссылку добавляем как пустую папку: пользователь видит, что она есть, но внутрь мы не заходим.
        else:
            node["children"].append(build_windows_tree_recursive(
                full_path, depth + 1, max_depth)) # Это рекурсивный шаг. Для обычной папки функция вызывает саму себя с путём этой папки и глубиной на 1 больше. Результат (готовый узел) добавляется в список детей.
    return node # возвращаем заполненный узел


def print_windows_tree(node: Dict[str, Any], indent: int = 0) -> None:
    """Визуализация: рекурсивная печать дерева с отступами."""
    if node["type"] == "directory":
        suffix = "\\" # папке в конце записи дерева добавим слеш
    else:
        suffix = "" # файл оставим как есть
    print("  " * indent + node["name"] + suffix) # добавляем отступы чтобы было нагляднее и суффикс
    for child in node.get("children", []): # node.get("children", []) берёт список детей. У файла такого ключа нет, тогда вернётся пустой список, и цикл ничего не делает. Это база рекурсии.
        print_windows_tree(child, indent + 1) # Для каждого ребёнка вызываем эту же функцию с отступом на 1 больше. Поэтому вложенные элементы сдвигаются вправо.


# ---------- Задание 2: рекурсивный навигатор с историей ----------

def recursive_path_explorer(start_path: str, history: List[str] = None
                            ) -> Generator[Tuple[str, List[str]], None, None]: # генератор выдаёт пары «строка и список строк». Два None значат, что в него ничего не отправляют и ничего не возвращают в конце.
    """Рекурсивный обход папок с историей: путь от старта до текущей папки."""
    if history is None:
        history = [] # При первом вызове создаём пустой список. Писать history=[] прямо в параметре нельзя: такой список общий для всех вызовов, и он накапливал бы старые данные.
    if start_path in history:  # Если эта папка уже есть в цепочке, значит, мы по кругу вернулись к одному из предков (цикл). Выходим.
        return # В генераторе return просто завершает его, ничего не выдавая.
    if len(history) > MAX_RECURSION_DEPTH:  # слишком глубоко
        return # Длина цепочки равна текущей глубине вложенности. Если глубина больше предела, дальше не идём. Это защита от слишком глубокой рекурсии.

    ok, items = list_directory(start_path)
    if not ok:  # это файл или нет доступа
        return

    history.append(start_path) # Добавляем текущую папку в цепочку: мы в неё вошли.
    yield start_path, list(history) # Отдаём наружу пару: путь и история. Здесь работа функции приостанавливается, пока цикл for не запросит следующее значение. list(history) создаёт копию. Если отдать сам history, он дальше изменяется (append и pop), и значения, которые вызывающий уже получил, тоже менялись бы.

    for item in items:
        if item["type"] == "directory":
            full_path = os.path.join(start_path, item["name"]) # Полный путь подпапки: C:\test_data и docs дают C:\test_data\docs.
            if not _is_link_or_junction(full_path):
                yield from recursive_path_explorer(full_path, history) # Рекурсия для генератора: вызываем эту же функцию для подпапки, а yield from пересылает наружу все её значения. Обычный вызов не подошёл бы: он создал бы генератор, но ничего бы не выдал. передаем тот же history, т.к. история продолжается

    history.pop()  # вышли из папки: убираем её из истории


def go_back(history: List[str]) -> str:
    """Шаг назад: возвращает предыдущий путь из истории."""
    if len(history) >= 2: # Если в цепочке хотя бы два элемента, предпоследний это папка, из которой мы пришли.
        return history[-2]
    if len(history) == 1: #В цепочке одна папка: мы в самом начале, назад идти некуда. Возвращаем текущую.
        return history[0]
    return "" # цепочка пуста вернем пустую строку

# ---------- Задание 3: рекурсивный анализатор структуры ----------

def _get_item_type(path: str, is_dir: bool) -> str:
    """Тип элемента: SYS, HIDDEN, DIR или FILE."""
    attrs = utils.get_file_attributes(path) # берет число-маску атрибутов винды
    if attrs & utils.FILE_ATTRIBUTE_SYSTEM: # проверяем на системность
        return "SYS"
    if attrs & utils.FILE_ATTRIBUTE_HIDDEN: # на скрытость
        return "HIDDEN"
    if is_dir: # смотрим папка ли это
        return "DIR"
    return "FILE" # иначе файл


def analyze_windows_structure_recursive(path: str, pattern: str = "*",
                                        level: int = 0
                                        ) -> List[Tuple[int, str, str]]: # path: что анализируем. pattern: шаблон, например *.exe. level: глубина, при первом вызове 0.
    """Рекурсивный анализ структуры каталогов с фильтром по шаблону."""
    result: List[Tuple[int, str, str]] = [] # Список для результата. Он наполняется кортежами (уровень, тип, путь).
    if level > MAX_RECURSION_DEPTH:  # одна из баз рекуурсии
        return result

    is_dir = os.path.isdir(path) # True, если папка
    name = os.path.basename(path) or path # Последний сегмент пути, то есть имя. or path срабатывает для корня диска (C:\).
    if is_dir or fnmatch.fnmatch(name.lower(), pattern.lower()): # fnmatch.fnmatch(имя, шаблон) сравнивает имя с шаблоном со звёздочкой: *.txt подходит report.txt. Приводим обе части к нижнему регистру, потому что в Windows регистр не важен.
        result.append((level, _get_item_type(path, is_dir), path)) # Добавляем кортеж: уровень, тип и путь. Для C:\Windows на уровне 0 получится (0, 'DIR', 'C:\Windows').

    if is_dir and not _is_link_or_junction(path): # Заходим внутрь, только если это папка и не ссылка. Ссылки пропускаем, чтобы не зациклиться.
        for child in sorted(utils.safe_windows_listdir(path)): # Берём список имён внутри папки (при ошибке доступа это пустой список) и сортируем по алфавиту, чтобы порядок был одинаковым.
            result += analyze_windows_structure_recursive( # Это рекурсия. Для каждого элемента вызываем эту же функцию с полным путём и уровнем на 1 больше. Возвращённый список дописывается к результату оператором +=
                os.path.join(path, child), pattern, level + 1) # Для файла вызов сам закончится: is_dir ложно, и он либо добавит файл, либо вернёт пустой список.
    return result
