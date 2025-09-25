from __future__ import annotations

import json
import multiprocessing as mp
import re
import time
import csv
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence
from urllib.parse import unquote

import pandas as pd
import requests
from bs4 import BeautifulSoup

API_URL = "https://vi.wikipedia.org/w/api.php"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 "
        "Safari/537.36"
    )
}
INPUT_CSV = Path("vietnam_universities.csv")
LECTURER_OUTPUT = Path("vietnam_university_lecturers.csv")
LINK_OUTPUT = Path("vietnam_university_lecturer_links.csv")
MAX_PROCESSES = 8
REQUEST_INTERVAL = 0.05
PROFILE_TIMINGS = True

CATEGORY_KEYWORDS = ("Giảng viên", "Cựu giảng viên", "Giáo sư", "Nhà giáo")
FULLNAME_LABELS = (
    "Tên khai sinh",
    "Tên đầy đủ",
    "Tên thật",
    "Tên khác",
    "Tên tiếng Việt",
)
BIRTH_LABELS = ("Sinh",)
NATIONALITY_LABELS = ("Quốc tịch",)

ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
VI_DATE_PATTERN = re.compile(r"\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}")
PAREN_PATTERN = re.compile(r"\([^)]*\)")
WHITESPACE_PATTERN = re.compile(r"\s+")


def read_universities() -> pd.DataFrame:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Không tìm thấy file {INPUT_CSV}")
    df = pd.read_csv(INPUT_CSV)
    if "name" not in df.columns or "page" not in df.columns:
        raise ValueError("File CSV cần có cột 'name' và 'page'")
    return df


def build_name_variants(name: str, page_fragment: str) -> list[str]:
    variants = {name.strip()}
    decoded = unquote(page_fragment).replace("_", " ").strip()
    if decoded:
        variants.add(decoded)
    base = name.split("(")[0].strip()
    variants.add(base)
    if "," in base:
        parts = [part.strip() for part in base.split(",") if part.strip()]
        variants.update(parts)
    clean = base.replace("Trường ", "").replace("Học viện ", "")
    variants.add(clean.strip())
    return [variant for variant in {v for v in variants if v}]


def search_categories(name_variants: Sequence[str]) -> set[str]:
    start_time = time.perf_counter()
    results: set[str] = set()
    for variant in name_variants:
        queries = [
            f'intitle:"Giảng viên {variant}"',
            f'intitle:"Cựu giảng viên {variant}"',
            f'intitle:"Giáo sư {variant}"',
            f'intitle:"Nhà giáo {variant}"',
        ]
        for query in queries:
            params = {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srnamespace": 14,
                "srlimit": 20,
                "format": "json",
            }
            try:
                resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
                resp.raise_for_status()
            except requests.RequestException:
                continue
            for item in resp.json().get("query", {}).get("search", []):
                title = item.get("title")
                if title:
                    results.add(title)
            time.sleep(REQUEST_INTERVAL)
    filtered = {cat for cat in results if any(keyword in cat for keyword in CATEGORY_KEYWORDS)}
    if PROFILE_TIMINGS:
        elapsed = time.perf_counter() - start_time
        print(
            f"  -> search_categories({name_variants[0]}) tìm {len(filtered)} danh mục trong {elapsed:.2f}s"
        )
    return filtered


def fetch_category_members(category: str, cmtype: str = "page|subcat") -> Iterator[dict[str, Any]]:
    params = {
        "action": "query",
        "list": "categorymembers",
        "cmtitle": category,
        "cmtype": cmtype,
        "cmlimit": "max",
        "format": "json",
    }
    while True:
        try:
            resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
            resp.raise_for_status()
        except requests.RequestException:
            return
        data = resp.json()
        for item in data.get("query", {}).get("categorymembers", []):
            yield item
        cont = data.get("continue")
        if not cont:
            break
        params.update(cont)
        time.sleep(REQUEST_INTERVAL)


def gather_category_pages(category: str, max_depth: int = 1) -> set[str]:
    pages: set[str] = set()
    visited: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(category, 0)])
    start_time = time.perf_counter()
    while queue:
        current, depth = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        for item in fetch_category_members(current, cmtype="page|subcat"):
            ns = item.get("ns")
            title = item.get("title")
            if not title:
                continue
            if ns == 0:
                pages.add(title)
            elif ns == 14 and depth < max_depth:
                if any(keyword in title for keyword in CATEGORY_KEYWORDS):
                    queue.append((title, depth + 1))
        time.sleep(REQUEST_INTERVAL)
    if PROFILE_TIMINGS:
        elapsed = time.perf_counter() - start_time
        print(f"    -> gather_category_pages({category}) thu được {len(pages)} trang trong {elapsed:.2f}s")
    return pages


def worker_search_categories(args: tuple[int, str, str]) -> tuple[int, str, str, list[str], float]:
    idx, name, page = args
    variants = build_name_variants(name, page)
    start = time.perf_counter()
    categories = search_categories(variants)
    elapsed = time.perf_counter() - start
    return idx, name, page, sorted(categories), elapsed


def worker_gather_category_pages(category: str) -> tuple[str, list[str], float]:
    start = time.perf_counter()
    pages = gather_category_pages(category)
    elapsed = time.perf_counter() - start
    return category, sorted(pages), elapsed


def collect_faculty(df: pd.DataFrame) -> dict[str, set[tuple[str, str]]]:
    lecturer_map: dict[str, set[tuple[str, str]]] = defaultdict(set)

    df_reset = df.reset_index(drop=True)
    tasks = [
        (idx, row.get("name"), row.get("page"))
        for idx, row in df_reset.iterrows()
        if isinstance(row.get("name"), str) and isinstance(row.get("page"), str)
    ]

    if not tasks:
        return lecturer_map

    processes = min(MAX_PROCESSES, mp.cpu_count())

    search_results: list[tuple[int, str, str, list[str], float]] = []
    print(f"Đang dò danh mục cho {len(tasks)} trường với {processes} tiến trình...")
    with mp.Pool(processes=processes) as pool:
        for idx, name, page, categories, elapsed in pool.imap_unordered(
            worker_search_categories, tasks
        ):
            search_results.append((idx, name, page, categories, elapsed))
            print(f"[{idx}] {name}: {len(categories)} danh mục sau {elapsed:.2f}s")

    category_to_universities: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for idx, name, page, categories, _ in search_results:
        for category in categories:
            category_to_universities[category].add((name, page))

    unique_categories = sorted(category_to_universities.keys())
    if not unique_categories:
        return lecturer_map

    print(
        f"Đang thu thập danh sách giảng viên từ {len(unique_categories)} thể loại với {processes} tiến trình..."
    )
    category_pages_map: dict[str, set[str]] = {}
    with mp.Pool(processes=processes) as pool:
        for category, pages, elapsed in pool.imap_unordered(
            worker_gather_category_pages, unique_categories
        ):
            category_pages_map[category] = set(pages)
            print(
                f"  -> {category}: {len(pages)} trang giảng viên sau {elapsed:.2f}s"
            )

    for category, universities in category_to_universities.items():
        pages_in_category = category_pages_map.get(category, set())
        if not pages_in_category:
            continue
        for lecturer_title in pages_in_category:
            for uni in universities:
                lecturer_map[lecturer_title].add(uni)

    return lecturer_map


def fetch_page_html(title: str) -> str | None:
    params = {
        "action": "parse",
        "page": title,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
    }
    try:
        resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
    except requests.RequestException:
        return None
    data = resp.json()
    if "error" in data:
        return None
    return data.get("parse", {}).get("text")


def extract_infobox(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="infobox")
    if table is None:
        return {}
    info: dict[str, str] = {}
    for row in table.find_all("tr"):
        header = row.find("th")
        value = row.find("td")
        if not header or not value:
            continue
        label = header.get_text(" ", strip=True)
        text = value.get_text(" ", strip=True)
        if label and text:
            info[label] = text
    return info


def clean_text(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = WHITESPACE_PATTERN.sub(" ", value).strip()
    return cleaned or None


def extract_full_name(info: dict[str, str], title: str) -> str:
    for label in FULLNAME_LABELS:
        if label in info:
            candidate = clean_text(info[label])
            if candidate:
                return candidate
    return title


def extract_birth_info(info: dict[str, str]) -> tuple[str | None, str | None]:
    for label in BIRTH_LABELS:
        raw = info.get(label)
        if not raw:
            continue
        birth_date = None
        iso = ISO_DATE_PATTERN.search(raw)
        if iso:
            birth_date = iso.group(0)
        else:
            vi = VI_DATE_PATTERN.search(raw)
            if vi:
                birth_date = vi.group(0)
        cleaned = PAREN_PATTERN.sub(" ", raw)
        cleaned = WHITESPACE_PATTERN.sub(" ", cleaned)
        birth_place = None
        if "tại" in cleaned:
            birth_place = cleaned.split("tại", 1)[1].strip().strip(",; ")
        elif "," in cleaned:
            birth_place = cleaned.split(",", 1)[1].strip()
        else:
            pieces = cleaned.split()
            if len(pieces) > 6:
                birth_place = " ".join(pieces[-5:])
        return birth_date, birth_place
    return None, None


def extract_nationality(info: dict[str, str]) -> str | None:
    for label in NATIONALITY_LABELS:
        if label in info:
            return clean_text(info[label])
    return None


def process_lecturer_task(
    args: tuple[str, list[tuple[str, str]]]
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    title, universities = args
    html = fetch_page_html(title)
    if not html:
        return (
            {
                "Lecturer": title,
                "fullName": title,
                "birthDate": None,
                "birthPlace": None,
                "nationality": None,
                "employedBy": "; ".join(sorted({name for name, _ in universities})),
                "page": title.replace(" ", "_"),
                "error": "Không tải được trang",
            },
            universities,
        )
    info = extract_infobox(html)
    full_name = extract_full_name(info, title)
    birth_date, birth_place = extract_birth_info(info)
    nationality = extract_nationality(info)
    employed_by = "; ".join(sorted({name for name, _ in universities}))
    return (
        {
            "Lecturer": title,
            "fullName": full_name,
            "birthDate": birth_date,
            "birthPlace": birth_place,
            "nationality": nationality,
            "employedBy": employed_by,
            "page": title.replace(" ", "_"),
            "error": None,
        },
        universities,
    )


def build_link_rows(lecturer_map: dict[str, set[tuple[str, str]]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for lecturer, universities in lecturer_map.items():
        lecturer_page = lecturer.replace(" ", "_")
        for uni_name, uni_page in sorted(universities):
            rows.append(
                {
                    "lecturerPage": lecturer_page,
                    "lecturerTitle": lecturer,
                    "universityName": uni_name,
                    "universityPage": uni_page,
                }
            )
    return rows


def crawl() -> None:
    df = read_universities()
    lecturer_map = collect_faculty(df)
    if not lecturer_map:
        print("Không tìm thấy giảng viên nào từ các danh mục.")
        return

    tasks = []
    for title, universities in lecturer_map.items():
        unique_unis = sorted({(name, page) for name, page in universities})
        tasks.append((title, unique_unis))

    if not tasks:
        print("Không có tác vụ giảng viên nào để xử lý")
        return

    lecturer_fieldnames = [
        "Lecturer",
        "fullName",
        "birthDate",
        "birthPlace",
        "nationality",
        "employedBy",
        "page",
        "error",
    ]
    link_fieldnames = [
        "lecturerPage",
        "lecturerTitle",
        "universityName",
        "universityPage",
    ]

    partial_results: list[dict[str, Any]] = []
    link_rows_all: list[dict[str, str]] = []

    processes = min(MAX_PROCESSES, mp.cpu_count())
    with open(LECTURER_OUTPUT, "w", newline="", encoding="utf-8-sig") as lect_file, \
        open(LINK_OUTPUT, "w", newline="", encoding="utf-8-sig") as link_file:
        lecturer_writer = csv.DictWriter(lect_file, fieldnames=lecturer_fieldnames)
        lecturer_writer.writeheader()
        link_writer = csv.DictWriter(link_file, fieldnames=link_fieldnames)
        link_writer.writeheader()

        with mp.Pool(processes=processes) as pool:
            for data, universities in pool.imap_unordered(
                process_lecturer_task, tasks
            ):
                data.setdefault("error", None)
                partial_results.append(data)
                lecturer_writer.writerow(data)
                lect_file.flush()

                for uni_name, uni_page in universities:
                    link_row = {
                        "lecturerPage": data["page"],
                        "lecturerTitle": data["Lecturer"],
                        "universityName": uni_name,
                        "universityPage": uni_page,
                    }
                    link_rows_all.append(link_row)
                    link_writer.writerow(link_row)
                link_file.flush()
                link_file.flush()

    lecturer_df = pd.DataFrame(partial_results)
    if "error" not in lecturer_df.columns:
        lecturer_df["error"] = None
    lecturer_df = lecturer_df.sort_values("Lecturer").reset_index(drop=True)
    lecturer_df.to_csv(LECTURER_OUTPUT, index=False, encoding="utf-8-sig")

    links_df = pd.DataFrame(link_rows_all)
    links_df = links_df.sort_values(["lecturerTitle", "universityName"]).reset_index(
        drop=True
    )
    links_df.to_csv(LINK_OUTPUT, index=False, encoding="utf-8-sig")

    sample = lecturer_df.head(5).to_dict(orient="records")
    print(json.dumps(sample, ensure_ascii=False, indent=2))
    print(
        f"Đã lưu {len(lecturer_df)} giảng viên vào {LECTURER_OUTPUT} "
        f"và {len(links_df)} liên kết vào {LINK_OUTPUT}"
    )


def main() -> None:
    start = time.time()
    crawl()
    elapsed = time.time() - start
    print(f"Hoàn thành trong {elapsed:.1f}s")


if __name__ == "__main__":
    main()
