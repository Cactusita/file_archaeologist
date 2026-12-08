import fnmatch
import hashlib
import math
import os
import re
from typing import List, Dict, Any, Tuple, Optional

import analysis
import navigation
import utils

MAX_DEPTH = 50
MB = 1024 * 1024
SYSTEM_EXTENSIONS = [".exe", ".dll", ".sys"]
BAD_SYMBOLS = '/:"<>|'

TEXT_EXTENSIONS = [".txt", ".md", ".log", ".py", ".csv", ".json",
                   ".xml", ".ini", ".cfg", ".html", ".bat"]
ENCODINGS = ["utf-8", "cp1251"]
BIG_FILE_SIZE = 1 * MB
MAX_CACHE_FILES = 500

SYNONYMS = {
    "файл": ["документ"],
    "документ": ["файл", "текст"],
    "картинка": ["изображение", "фото"],
    "программа": ["приложение"],
    "ошибка": ["error", "сбой"],
    "file": ["document"],
    "document": ["file", "text"],
    "error": ["ошибка", "fail"],
    "program": ["application", "app"],
}

EXE_EXTENSIONS = [".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".scr",
                  ".msi"]
DOC_EXTENSIONS = [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".txt", ".jpg",
                  ".png"]
UNUSUAL_FOLDERS = ["temp", "downloads", "desktop", "appdata"]

CONTENT_CACHE: Dict[str, str] = {}
SEARCH_CONTEXT: Dict[str, Any] = {}


def is_link(path: str) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


def get_all_files(path: str,
                  depth: int = 0) -> List[Tuple[str, Dict[str, Any]]]:
    result = []
    if depth > MAX_DEPTH:
        return result

    ok, items = navigation.list_directory(path)
    if not ok:
        return result

    for item in items:
        full_path = os.path.join(path, item["name"])
        if item["type"] == "file":
            result.append((full_path, item))
        elif item["type"] == "directory" and not is_link(full_path):
            result.extend(get_all_files(full_path, depth + 1))
    return result


def get_extension(name: str) -> str:
    return os.path.splitext(name)[1].lower()


def fix_extensions(extensions: List[str]) -> List[str]:
    result = []
    for ext in extensions:
        ext = ext.strip().lower()
        if ext == "":
            continue
        if not ext.startswith("."):
            ext = "." + ext
        if ext not in result:
            result.append(ext)
    return result


def get_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def is_inside(path: str, parent: str) -> bool:
    path = os.path.abspath(path).lower().rstrip("\\")
    parent = os.path.abspath(parent).lower().rstrip("\\")
    return path == parent or path.startswith(parent + "\\")


def get_system_directories() -> List[str]:
    windows_dir = os.environ.get("SystemRoot", "C:\\Windows")
    program_files = os.environ.get("ProgramFiles", "C:\\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)",
                                       "C:\\Program Files (x86)")
    result = []
    for folder in [windows_dir, program_files, program_files_x86]:
        if os.path.isdir(folder):
            result.append(folder)
    return result


def find_files_windows(pattern: str, path: str,
                       case_sensitive: bool = False,
                       show_progress: bool = False) -> List[str]:
    if pattern == "":
        return []
    if not case_sensitive:
        pattern = pattern.lower()

    total = 0
    if show_progress:
        ok, total = analysis.count_files(path)
        if not ok:
            total = 0

    found = []
    checked = 0
    for full_path, item in get_all_files(path):
        checked += 1
        name = item["name"]
        if not case_sensitive:
            name = name.lower()
        if fnmatch.fnmatchcase(name, pattern):
            found.append(full_path)
        if show_progress and checked % 200 == 0:
            print(f"\rПроверено файлов: {checked} из {total}", end="")

    if show_progress:
        print(f"\rПроверено файлов: {checked} из {total}")
    return found


def find_by_windows_extension(extensions: List[str], path: str,
                              use_analysis: bool = True) -> List[str]:
    wanted = fix_extensions(extensions)
    if len(wanted) == 0:
        return []

    if use_analysis:
        ok, stats = analysis.analyze_windows_file_types(path)
        if ok and stats:
            present = [str(key).lower() for key in stats]
            found_any = False
            for ext in wanted:
                if ext in present:
                    found_any = True
            if not found_any:
                return []

    found = []
    for full_path, item in get_all_files(path):
        if get_extension(item["name"]) in wanted:
            found.append(full_path)
    return found


def find_large_files_windows(min_size_mb: float,
                             path: str) -> List[Dict[str, Any]]:
    if min_size_mb < 0:
        return []

    ok, total_bytes = analysis.count_bytes(path)
    if ok and total_bytes < min_size_mb * MB:
        return []

    results = []
    for full_path, item in get_all_files(path):
        size = item["size"]
        if size >= min_size_mb * MB:
            results.append({
                "path": full_path,
                "size_mb": round(size / MB, 1),
                "type": get_extension(item["name"]),
            })

    results.sort(key=lambda x: x["size_mb"], reverse=True)
    return results


def find_windows_system_files(path: str) -> List[str]:
    roots = []
    for folder in get_system_directories():
        if is_inside(path, folder):
            roots.append(path)
        elif is_inside(folder, path):
            roots.append(folder)

    found = []
    for root in roots:
        for full_path, item in get_all_files(root):
            if get_extension(item["name"]) in SYSTEM_EXTENSIONS:
                found.append(full_path)
    return found


def print_attributes(paths: List[str]) -> None:
    try:
        folder = os.path.commonpath([os.path.dirname(p) for p in paths])
    except ValueError:
        return
    stats = analysis.get_windows_file_attributes_stats(folder)
    print(f"Атрибуты файлов в {folder}: {stats}")


def format_windows_search_results(results: List, search_type: str) -> None:
    if len(results) == 0:
        print("Ничего не найдено.")
        return

    total_bytes = 0
    print("-" * 70)

    match search_type:
        case "name" | "extension" | "system":
            print(f"Найдено файлов: {len(results)}")
            for file_path in results:
                size = get_size(file_path)
                total_bytes += size
                print(f"{utils.format_size(size):>10}  {file_path}")
            print_attributes(results)
        case "large":
            print(f"Найдено крупных файлов: {len(results)}")
            for entry in results:
                size = int(entry["size_mb"] * MB)
                total_bytes += size
                print(f"{utils.format_size(size):>10}  {entry['type']:<6} "
                      f"{entry['path']}")
            print_attributes([entry["path"] for entry in results])

    print("-" * 70)
    print("Общий размер найденного:", utils.format_size(total_bytes))


def read_text(path: str) -> str:
    if get_size(path) > BIG_FILE_SIZE:
        return ""
    for encoding in ENCODINGS:
        try:
            with open(path, "r", encoding=encoding) as file:
                return file.read()
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    return ""


def find_lines(path: str, regex: re.Pattern,
               content_cache: Dict[str, str]) -> List[int]:
    text = content_cache.get(path)
    if text is None:
        text = read_text(path)
        if len(content_cache) < MAX_CACHE_FILES:
            content_cache[path] = text
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if regex.search(line):
            lines.append(number)
    return lines


def search_in_folder(path: str, regex: re.Pattern, extensions: List[str],
                     content_cache: Dict[str, str],
                     results: List[Tuple[str, List[int]]],
                     depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        return
    ok, items = navigation.list_directory(path)
    if not ok:
        return

    for item in items:
        full_path = os.path.join(path, item["name"])
        if item["type"] == "directory":
            if not is_link(full_path):
                search_in_folder(full_path, regex, extensions,
                                 content_cache, results, depth + 1)
        elif item["type"] == "file":
            if get_extension(item["name"]) in extensions:
                lines = find_lines(full_path, regex, content_cache)
                if lines:
                    results.append((full_path, lines))


def recursive_content_search(root_path: str, search_pattern: str,
                             file_extensions: Optional[List[str]] = None,
                             content_cache: Optional[Dict[str, str]] = None
                             ) -> List[Tuple[str, List[int]]]:
    if search_pattern == "":
        return []
    if content_cache is None:
        content_cache = {}
    if file_extensions is None:
        extensions = TEXT_EXTENSIONS
    else:
        extensions = fix_extensions(file_extensions)

    try:
        regex = re.compile(search_pattern, re.IGNORECASE)
    except re.error:
        regex = re.compile(re.escape(search_pattern), re.IGNORECASE)

    results = []
    try:
        search_in_folder(root_path, regex, extensions, content_cache,
                         results)
    except KeyboardInterrupt:
        print("\nПоиск прерван, показано то, что успели найти.")
    return results


def get_words(text: str) -> List[str]:
    words = []
    for word in re.findall(r"[^\W_]+", text.lower()):
        if len(word) >= 3:
            words.append(word[:4])
    return words


def expand_query(query: str) -> List[str]:
    terms = get_words(query)
    for term in list(terms):
        for key, values in SYNONYMS.items():
            if key[:4] == term:
                for synonym in values:
                    if synonym[:4] not in terms:
                        terms.append(synonym[:4])
    return terms


def add_to_index(path: str, index: Dict[str, List[str]],
                 words_cache: Dict[str, List[str]],
                 depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        return
    ok, items = navigation.list_directory(path)
    if not ok:
        return

    for item in items:
        full_path = os.path.join(path, item["name"])
        if item["type"] == "directory":
            if not is_link(full_path):
                add_to_index(full_path, index, words_cache, depth + 1)
        elif item["type"] == "file":
            if get_extension(item["name"]) in TEXT_EXTENSIONS:
                if full_path not in words_cache:
                    words_cache[full_path] = get_words(read_text(full_path))
                if len(words_cache[full_path]) > 0:
                    index[full_path] = words_cache[full_path]


def smart_recursive_search(root_path: str, query: str,
                           search_context: Optional[Dict[str, Any]] = None,
                           relevance_threshold: float = 0.5
                           ) -> List[Tuple[str, float]]:
    if search_context is None:
        search_context = {}
    if "history" not in search_context:
        search_context["history"] = []
    if "words" not in search_context:
        search_context["words"] = {}
    if "results" not in search_context:
        search_context["results"] = {}
    words_cache = search_context["words"]
    results_cache = search_context["results"]

    query = query.strip()
    cache_key = f"{root_path}|{query}|{relevance_threshold}".lower()
    if cache_key in results_cache:
        return results_cache[cache_key]

    terms = expand_query(query)
    search_context["history"].append(query)
    if len(terms) == 0:
        return []

    index = {}
    try:
        add_to_index(root_path, index, words_cache)
    except KeyboardInterrupt:
        print("\nПоиск прерван.")
        return []

    scores = {}
    for file_path in index:
        scores[file_path] = 0

    for term in terms:
        docs_with_term = 0
        for words in index.values():
            if term in words:
                docs_with_term += 1
        idf = math.log((len(index) + 1) / (docs_with_term + 1)) + 1
        for file_path in index:
            words = index[file_path]
            tf = words.count(term) / len(words)
            scores[file_path] += tf * idf

    results = []
    if len(scores) > 0:
        best = max(scores.values())
        for file_path in scores:
            score = scores[file_path]
            if score > 0 and score / best >= relevance_threshold:
                results.append((file_path, round(score / best, 2)))
    results.sort(key=lambda x: x[1], reverse=True)

    results_cache[cache_key] = results
    return results


def get_folder_trust(folder: str, unusual: List[str],
                     system_dirs: List[str]) -> str:
    for part in folder.lower().split("\\"):
        if part in unusual:
            return "untrusted"
    for system_dir in system_dirs:
        if is_inside(folder, system_dir):
            return "trusted"
    return "unknown"


def get_file_hash(path: str, hash_cache: Dict[str, str]) -> str:
    if path not in hash_cache:
        try:
            with open(path, "rb") as file:
                hash_cache[path] = hashlib.sha256(file.read()).hexdigest()
        except OSError:
            return ""
    return hash_cache[path]


def find_problems(full_path: str, item: Dict[str, Any], trust: str,
                  rules: Dict[str, Any],
                  hash_cache: Dict[str, str]) -> List[Tuple[str, str]]:
    name = item["name"]
    is_exe = get_extension(name) in rules["exe"]
    problems = []

    if item.get("hidden", False):
        if is_exe:
            problems.append(("high", "Скрытый исполняемый файл"))
        elif trust != "trusted":
            problems.append(("low", "Скрытый файл"))

    if is_exe:
        inner_ext = get_extension(os.path.splitext(name)[0])
        if inner_ext in rules["doc"]:
            problems.append(("high", f"Двойное расширение: {name}"))
        if trust == "untrusted":
            problems.append(("medium",
                             "Исполняемый файл в нетипичной папке"))

    if is_exe and len(problems) > 0:
        if get_file_hash(full_path, hash_cache) in rules["bad_hashes"]:
            problems.append(("high", "Хеш совпадает с вредоносным файлом"))
    return problems


def scan_folder(path: str, rules: Dict[str, Any],
                scan_context: Dict[str, Any],
                report: Dict[str, List[Dict]], depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        return
    ok, items = navigation.list_directory(path)
    if not ok:
        return

    trust = get_folder_trust(path, rules["unusual"], rules["system_dirs"])
    scan_context["trust_map"][path] = trust

    for item in items:
        full_path = os.path.join(path, item["name"])
        if item["type"] == "directory":
            if not is_link(full_path):
                scan_folder(full_path, rules, scan_context, report, depth + 1)
        elif item["type"] == "file":
            problems = find_problems(full_path, item, trust, rules,
                                     scan_context["hash_cache"])
            for level, reason in problems:
                report[level].append({"path": full_path, "reason": reason})


def recursive_security_scan(root_path: str,
                            security_rules: Dict[str, Any],
                            scan_context: Optional[Dict[str, Any]] = None
                            ) -> Dict[str, List[Dict]]:
    bad_hashes = [h.lower() for h in security_rules.get("bad_hashes", [])]
    rules = {
        "exe": security_rules.get("executable_extensions", EXE_EXTENSIONS),
        "doc": security_rules.get("document_extensions", DOC_EXTENSIONS),
        "unusual": security_rules.get("unusual_folders", UNUSUAL_FOLDERS),
        "bad_hashes": bad_hashes,
        "system_dirs": get_system_directories(),
    }

    if scan_context is None:
        scan_context = {}
    scan_context.setdefault("hash_cache", {})
    scan_context.setdefault("trust_map", {})

    report = {"high": [], "medium": [], "low": []}
    try:
        scan_folder(root_path, rules, scan_context, report)
    except KeyboardInterrupt:
        print("\nСканирование прервано, отчёт неполный.")
    return report


def print_security_report(report: Dict[str, List[Dict]]) -> None:
    levels = [("high", "ВЫСОКИЙ"), ("medium", "СРЕДНИЙ"), ("low", "НИЗКИЙ")]
    total = 0
    print("-" * 70)
    for key, title in levels:
        problems = report[key]
        total += len(problems)
        print(f"Уровень опасности {title}: {len(problems)}")
        for problem in problems[:20]:
            print(f"  {problem['path']}  -  {problem['reason']}")
        if len(problems) > 20:
            print(f"  ... и ещё {len(problems) - 20}")
    print("-" * 70)
    print("Всего найдено проблем:", total)


def print_content_results(results: List[Tuple[str, List[int]]]) -> None:
    if len(results) == 0:
        print("Ничего не найдено.")
        return
    print("-" * 70)
    print(f"Найдено в файлах: {len(results)}")
    for file_path, lines in results:
        shown = ", ".join([str(number) for number in lines[:10]])
        if len(lines) > 10:
            shown += ", ..."
        print(f"{file_path}\n    строки: {shown}")


def search_menu_handler(current_path: str) -> bool:
    is_valid, error = utils.validate_windows_path(current_path)
    if not is_valid:
        print("Некорректный путь:", error)
        return False

    print(f"\n=== ПОИСК в {current_path} ===")
    print("1. По маске имени (*, ?)")
    print("2. По расширениям")
    print("3. Крупные файлы")
    print("4. Системные файлы Windows (.exe, .dll, .sys)")
    print("5. По содержимому файлов (текст или регулярка)")
    print("6. Умный поиск по смыслу")
    print("7. Сканирование безопасности")
    print("0. Выход")
    choice = input("Выберите пункт: ").strip()

    match choice:
        case "1":
            pattern = input("Маска (например, *.txt): ").strip()
            if pattern == "":
                print("Маска не задана.")
                return True
            for symbol in BAD_SYMBOLS:
                if symbol in pattern:
                    print("В маске нельзя использовать:", BAD_SYMBOLS)
                    return True
            results = find_files_windows(pattern, current_path,
                                         show_progress=True)
            format_windows_search_results(results, "name")
        case "2":
            text = input("Расширения через запятую (exe, dll): ")
            extensions = text.split(",")
            results = find_by_windows_extension(extensions, current_path)
            format_windows_search_results(results, "extension")
        case "3":
            text = input("Минимальный размер в МБ: ").replace(",", ".")
            try:
                min_size = float(text)
            except ValueError:
                print("Нужно ввести число, например 100 или 12.5")
                return True
            results = find_large_files_windows(min_size, current_path)
            format_windows_search_results(results, "large")
        case "4":
            results = find_windows_system_files(current_path)
            format_windows_search_results(results, "system")
        case "5":
            pattern = input("Текст или регулярное выражение: ").strip()
            if pattern == "":
                print("Запрос не задан.")
                return True
            text = input("Расширения через запятую "
                         "(Enter - все текстовые файлы): ").strip()
            extensions = None
            if text != "":
                extensions = text.split(",")
            content_results = recursive_content_search(
                current_path, pattern, extensions, CONTENT_CACHE)
            print_content_results(content_results)
        case "6":
            query = input("Что ищем (по смыслу): ").strip()
            if query == "":
                print("Запрос не задан.")
                return True
            smart_results = smart_recursive_search(current_path, query,
                                                   SEARCH_CONTEXT)
            if len(smart_results) == 0:
                print("Ничего не найдено.")
            for file_path, score in smart_results[:20]:
                print(f"{score:>5}  {file_path}")
        case "7":
            report = recursive_security_scan(current_path, {})
            print_security_report(report)
        case "0":
            return False
        case _:
            print("Такого пункта нет.")
    return True