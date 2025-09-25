import csv
from collections import OrderedDict
from pathlib import Path

import requests
from bs4 import BeautifulSoup
import pandas as pd

URL = "https://vi.wikipedia.org/wiki/Danh_s%C3%A1ch_tr%C6%B0%E1%BB%9Dng_%C4%91%E1%BA%A1i_h%E1%BB%8Dc,_h%E1%BB%8Dc_vi%E1%BB%87n_v%C3%A0_cao_%C4%91%E1%BA%B3ng_t%E1%BA%A1i_Vi%E1%BB%87t_Nam"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}
EXCLUDED_PREFIXES = ("/wiki/Wikipedia:", "/wiki/Th%E1%BB%83_lo%E1%BA%A1i:", "/wiki/Help:")
OUTPUT_PATH = Path("vietnam_universities.csv")
MAX_ROWS = 300


def fetch_html(url: str) -> str:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response.text


def extract_university_links(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    content = soup.find("div", class_="mw-parser-output")
    if content is None:
        raise ValueError("Không tìm thấy nội dung chính trong trang Wikipedia")

    results: "OrderedDict[str, dict]" = OrderedDict()

    for anchor in content.find_all("a", href=True):
        title = anchor.get("title")
        href = anchor.get("href")
        if not title or not href:
            continue
        if not href.startswith("/wiki/"):
            continue
        if href.startswith(EXCLUDED_PREFIXES):
            continue

        name = anchor.get_text(strip=True)
        if not name:
            continue
        if "Đại học" not in name and "Học viện" not in name:
            continue

        key = href.split("#", 1)[0]
        if key not in results:
            results[key] = {
                "name": name,
                "page": href.removeprefix("/wiki/")
            }

        if len(results) >= MAX_ROWS:
            break

    return list(results.values())


def save_to_csv(rows: list[dict], path: Path) -> None:
    df = pd.DataFrame(rows)
    df = df.drop_duplicates().dropna()
    df = df[df["name"].str.len() > 0].head(MAX_ROWS).reset_index(drop=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")


def main() -> None:
    html = fetch_html(URL)
    universities = extract_university_links(html)
    save_to_csv(universities, OUTPUT_PATH)

    preview = universities[:10]
    print("Top 10 trường lấy được:")
    for idx, uni in enumerate(preview, 1):
        print(f"{idx:>2}. {uni['name']} -> {uni['page']}")


if __name__ == "__main__":
    main()
