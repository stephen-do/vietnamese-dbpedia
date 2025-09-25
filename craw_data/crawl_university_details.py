from __future__ import annotations

import json
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any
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
OUTPUT_CSV = Path("vietnam_universities_details.csv")
REQUEST_INTERVAL = 0.2  # seconds

FIELD_LABELS = {
    "shortName": [
        "Tên viết tắt",
        "Tên gọi khác",
        "Tên rút gọn",
        "Tên ngắn gọn",
        "Viết tắt",
    ],
    "foundingYearOrg": [
        "Thành lập",
        "Ngày thành lập",
        "Năm thành lập",
        "Thành lập năm",
    ],
    "homepageOrg": [
        "Website",
        "Trang web",
        "Cổng thông tin",
    ],
    "academicStaffSize": [
        "Giảng viên",
        "Nhân viên",
        "Cán bộ",
        "Đội ngũ giảng viên",
    ],
    "numberOfStudents": [
        "Sinh viên",
        "Sinh viên đại học",
        "Sinh viên sau đại học",
        "Học viên",
        "Quy mô đào tạo",
    ],
    "headOfUniversity": [
        "Giám đốc",
        "Hiệu trưởng",
        "Chủ tịch",
        "Viện trưởng",
        "Hiệu phó",
    ],
    "city": [
        "Thành phố",
        "Thành phố trực thuộc",
        "Thành phố/Thị trấn",
        "Thành phố lớn nhất",
        "Trụ sở",
        "Trụ sở chính",
        "Địa chỉ",
    ],
    "province": [
        "Tỉnh",
        "Bang",
        "Khu vực",
        "Vùng",
    ],
}

YEAR_PATTERN = re.compile(r"(1[89]\d{2}|20\d{2})")
NUMBER_PATTERN = re.compile(r"(\d+[\d.,\s]*)")
URL_PATTERN = re.compile(r"https?://[^\s]+", re.IGNORECASE)


def read_input() -> pd.DataFrame:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Không tìm thấy file {INPUT_CSV}")
    df = pd.read_csv(INPUT_CSV)
    if "page" not in df.columns:
        raise ValueError("File CSV không có cột 'page'")
    return df


def fetch_page_html(title: str) -> str | None:
    params = {
        "action": "parse",
        "page": title,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
    }
    response = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    if "error" in data:
        return None
    return data.get("parse", {}).get("text")


def extract_infobox(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="infobox")
    if table is None:
        return {}

    results: dict[str, str] = {}
    for row in table.find_all("tr"):
        header = row.find("th")
        value = row.find("td")
        if not header or not value:
            continue
        label = header.get_text(" ", strip=True)
        text = value.get_text(" ", strip=True)
        if label and text:
            results[label] = text
    return results


def extract_first_year(value: str | None) -> str | None:
    if not value:
        return None
    match = YEAR_PATTERN.search(value)
    if match:
        return match.group(0)
    return None


def extract_first_number(value: str | None) -> str | None:
    if not value:
        return None
    match = NUMBER_PATTERN.search(value)
    if not match:
        return None
    number = match.group(1)
    number = number.replace(" ", "").replace(",", "").replace(".", "")
    return number or None


def extract_first_url(value: str | None) -> str | None:
    if not value:
        return None
    match = URL_PATTERN.search(value)
    if match:
        return match.group(0)
    return None


def normalize_value(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned or None


def pick_field(data: dict[str, str], labels: list[str]) -> str | None:
    for label in labels:
        if label in data:
            return data[label]
    return None


def extract_city_and_province(raw_value: str | None) -> tuple[str | None, str | None]:
    if not raw_value:
        return None, None

    parts = [part.strip() for part in raw_value.split(",") if part.strip()]
    if not parts:
        return None, None

    if len(parts) == 1:
        return parts[0], None

    city = parts[-2] if len(parts) >= 2 else parts[-1]
    province = parts[-1]
    return city, province


def choose_city(data: dict[str, str]) -> tuple[str | None, str | None]:
    for label in FIELD_LABELS["city"]:
        if label in data:
            return extract_city_and_province(data[label])
    return None, None


def choose_province(data: dict[str, str]) -> str | None:
    for label in FIELD_LABELS["province"]:
        if label in data:
            province_raw = normalize_value(data[label])
            if not province_raw:
                continue
            if "," in province_raw:
                return province_raw.split(",")[-1].strip()
            return province_raw
    return None


def build_record(name: str, page_title: str, info: dict[str, str]) -> dict[str, Any]:
    record: dict[str, Any] = {
        "name": name,
        "shortName": None,
        "foundingYearOrg": None,
        "homepageOrg": None,
        "academicStaffSize": None,
        "homepageEdu": None,
        "numberOfStudents": None,
        "headOfUniversity": None,
        "city": None,
        "province": None,
        "page": page_title,
    }

    raw_short = pick_field(info, FIELD_LABELS["shortName"])
    record["shortName"] = normalize_value(raw_short)

    raw_found = pick_field(info, FIELD_LABELS["foundingYearOrg"])
    record["foundingYearOrg"] = extract_first_year(raw_found)

    raw_homepage = pick_field(info, FIELD_LABELS["homepageOrg"])
    homepage_url = extract_first_url(raw_homepage)
    record["homepageOrg"] = homepage_url or normalize_value(raw_homepage)

    if homepage_url and ".edu" in homepage_url:
        record["homepageEdu"] = homepage_url
    else:
        record["homepageEdu"] = homepage_url

    raw_staff = pick_field(info, FIELD_LABELS["academicStaffSize"])
    record["academicStaffSize"] = extract_first_number(raw_staff)

    raw_students = pick_field(info, FIELD_LABELS["numberOfStudents"])
    record["numberOfStudents"] = extract_first_number(raw_students)

    raw_head = pick_field(info, FIELD_LABELS["headOfUniversity"])
    record["headOfUniversity"] = normalize_value(raw_head)

    city_from_city, province_from_city = choose_city(info)
    record["city"] = city_from_city

    province_direct = choose_province(info)
    record["province"] = province_direct or province_from_city

    return record


def crawl() -> list[dict[str, Any]]:
    df = read_input()
    records: list[dict[str, Any]] = []

    for idx, row in df.iterrows():
        name = row.get("name")
        page_fragment = row.get("page")
        if not isinstance(name, str) or not isinstance(page_fragment, str):
            continue
        title = unquote(page_fragment)
        try:
            html = fetch_page_html(title)
        except requests.RequestException as exc:
            print(f"Lỗi khi tải {title}: {exc}")
            records.append(
                {
                    "name": name,
                    "shortName": None,
                    "foundingYearOrg": None,
                    "homepageOrg": None,
                    "academicStaffSize": None,
                    "homepageEdu": None,
                    "numberOfStudents": None,
                    "headOfUniversity": None,
                    "city": None,
                    "province": None,
                    "page": title,
                    "error": str(exc),
                }
            )
            continue

        if not html:
            records.append(
                {
                    "name": name,
                    "shortName": None,
                    "foundingYearOrg": None,
                    "homepageOrg": None,
                    "academicStaffSize": None,
                    "homepageEdu": None,
                    "numberOfStudents": None,
                    "headOfUniversity": None,
                    "city": None,
                    "province": None,
                    "page": title,
                    "error": "Không tìm thấy nội dung",
                }
            )
            continue

        info = extract_infobox(html)
        record = build_record(name, title, info)
        records.append(record)

        time.sleep(REQUEST_INTERVAL)

    return records


def main() -> None:
    records = crawl()
    df = pd.DataFrame(records)
    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    sample = df.head(5).to_dict(orient="records")
    print(json.dumps(sample, ensure_ascii=False, indent=2))
    print(f"Đã lưu {len(df)} dòng vào {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
