from __future__ import annotations

import json
import multiprocessing as mp
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator
from urllib.parse import unquote

import pandas as pd
import requests
from bs4 import BeautifulSoup

API_URL = "https://vi.wikipedia.org/w/api.php"
WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 "
        "Safari/537.36"
    )
}
INPUT_CSV = Path("vietnam_universities.csv")
OUTPUT_CSV = Path("vietnam_university_locations.csv")
MAX_PROCESSES = 8
REQUEST_INTERVAL = 0.05

CITY_LABELS = (
    "Thành phố",
    "Thành phố trực thuộc",
    "Thành phố/Thị trấn",
    "Thành phố/Tỉnh",
    "Trụ sở",
    "Trụ sở chính",
    "Địa chỉ",
)
PROVINCE_LABELS = (
    "Tỉnh",
    "Tỉnh/Thành phố",
    "Bang",
    "Khu vực",
    "Vùng",
)
COUNTRY_LABELS = (
    "Quốc gia",
    "Quốc gia / Vùng lãnh thổ",
    "Quốc gia/Vùng lãnh thổ",
)
ADDRESS_LABELS = (
    "Địa chỉ",
    "Trụ sở",
    "Trụ sở chính",
)
COORDINATE_LABELS = ("Tọa độ", "Tọa độ địa lý")

SPLIT_PATTERN = re.compile(r"[,;/\n]| - ")
COUNTRY_MATCH = re.compile(r"việt\s+nam", re.IGNORECASE)
CITY_HINTS = (
    "thành phố",
    "tp",
    "quận",
    "thị xã",
    "thị trấn",
    "phố",
)
PROVINCE_HINTS = (
    "tỉnh",
    "thành phố",
    "tp",
)

CITY_KEYWORDS = (
    "thành phố",
    "thủ đô",
    "city",
    "municipality",
    "thị xã",
    "thị trấn",
    "urban district",
    "đô thị",
)

PROVINCE_KEYWORDS = (
    "tỉnh",
    "province",
    "thành phố trực thuộc trung ương",
    "centrally governed city",
    "region",
)

DISTRICT_KEYWORDS = (
    "quận",
    "district",
    "huyện",
    "county",
    "thị xã",
    "thành phố thuộc tỉnh",
)

CITY_INSTANCE_IDS = {
    "Q515",  # city
    "Q1637706",  # municipality of Vietnam
    "Q1549591",  # big city
    "Q1381899",  # centrally controlled city of Vietnam
    "Q484170",  # town
    "Q262166",  # provincial city of Vietnam
}

PROVINCE_INSTANCE_IDS = {
    "Q2824648",  # province of Vietnam
    "Q5098",  # province
    "Q19785217",  # municipality directly under central government
    "Q179164",  # region of Vietnam
}

DISTRICT_INSTANCE_IDS = {
    "Q532",  # administrative district
    "Q15284",  # district of Vietnam
    "Q1637706",  # also municipal city but keep for fallback
    "Q185892",  # district of Vietnam
    "Q262166",  # provincial city of Vietnam
    "Q1343137",  # urban district
}

CENTRALLY_RUN_CITIES = {
    "Hà Nội",
    "Thành phố Hồ Chí Minh",
    "Hải Phòng",
    "Đà Nẵng",
    "Cần Thơ",
}


@dataclass
class LocationResult:
    name: str
    page: str
    country: str | None
    city: str | None
    province: str | None
    latitude: float | None
    longitude: float | None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "page": self.page,
            "country": self.country,
            "city": self.city,
            "province": self.province,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "error": self.error,
        }


def read_universities() -> pd.DataFrame:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Không tìm thấy file {INPUT_CSV}")
    df = pd.read_csv(INPUT_CSV)
    if "name" not in df.columns or "page" not in df.columns:
        raise ValueError("CSV cần có cột 'name' và 'page'")
    return df


def fetch_page_html(title: str) -> str | None:
    params = {
        "action": "parse",
        "page": title,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
        "redirects": "1",
    }
    try:
        resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as exc:
        return None
    finally:
        time.sleep(REQUEST_INTERVAL)
    data = resp.json()
    if "error" in data:
        return None
    return data.get("parse", {}).get("text")


def fetch_coordinates(title: str) -> tuple[float | None, float | None]:
    params = {
        "action": "query",
        "prop": "coordinates",
        "titles": title,
        "colimit": "1",
        "format": "json",
        "formatversion": "2",
        "redirects": "1",
    }
    try:
        resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException:
        return None, None
    finally:
        time.sleep(REQUEST_INTERVAL)

    pages = data.get("query", {}).get("pages", [])
    if not pages:
        return None, None
    coordinates = pages[0].get("coordinates")
    if not coordinates:
        return None, None
    coord = coordinates[0]
    lat = coord.get("lat")
    lon = coord.get("lon")
    return lat, lon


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


def pick_field(info: dict[str, str], labels: Iterable[str]) -> str | None:
    for label in labels:
        if label in info:
            value = info[label].strip()
            if value:
                return value
    return None


def split_location_value(value: str | None) -> list[str]:
    if not value:
        return []
    parts = [part.strip() for part in SPLIT_PATTERN.split(value) if part and part.strip()]
    return parts


def detect_country(info: dict[str, str], segments: list[str]) -> str | None:
    direct = pick_field(info, COUNTRY_LABELS)
    if direct:
        if COUNTRY_MATCH.search(direct):
            return "Việt Nam"
        return direct
    for segment in reversed(segments):
        if COUNTRY_MATCH.search(segment):
            return "Việt Nam"
    return "Việt Nam"


def detect_city(info: dict[str, str], segments: list[str]) -> str | None:
    direct = pick_field(info, CITY_LABELS)
    if direct:
        segments_direct = split_location_value(direct)
        for segment in segments_direct:
            lower = segment.lower()
            if any(hint in lower for hint in CITY_HINTS):
                return segment
        if segments_direct:
            return segments_direct[0]
        return direct.strip()
    for segment in segments:
        lower = segment.lower()
        if any(hint in lower for hint in CITY_HINTS):
            return segment
    if segments:
        return segments[0]
    return None


def detect_province(info: dict[str, str], segments: list[str], city: str | None) -> str | None:
    direct = pick_field(info, PROVINCE_LABELS)
    if direct:
        segments_direct = split_location_value(direct)
        if segments_direct:
            return segments_direct[-1]
        return direct.strip()
    for segment in reversed(segments):
        lower = segment.lower()
        if any(hint in lower for hint in PROVINCE_HINTS):
            if city and segment.strip() == city.strip():
                continue
            return segment
    return None


def detect_segments(info: dict[str, str]) -> list[str]:
    for label in ADDRESS_LABELS:
        if label in info:
            segments = split_location_value(info[label])
            if segments:
                return segments
    for label in CITY_LABELS:
        if label in info:
            segments = split_location_value(info[label])
            if segments:
                return segments
    return []


def wikipedia_title_to_wikidata_id(title: str) -> str | None:
    params = {
        "action": "query",
        "prop": "pageprops",
        "titles": title,
        "format": "json",
        "formatversion": "2",
    }
    try:
        resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException:
        return None
    finally:
        time.sleep(REQUEST_INTERVAL)
    pages = data.get("query", {}).get("pages", [])
    if not pages:
        return None
    page = pages[0]
    pageprops = page.get("pageprops")
    if not pageprops:
        return None
    return pageprops.get("wikibase_item")


def chunked(iterable: Iterable[str], size: int = 50) -> Iterator[list[str]]:
    chunk: list[str] = []
    for item in iterable:
        chunk.append(item)
        if len(chunk) == size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def fetch_wikidata_entities(ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    id_list = [entity_id for entity_id in ids if entity_id]
    entities: dict[str, dict[str, Any]] = {}
    for batch in chunked(id_list, 40):
        params = {
            "action": "wbgetentities",
            "ids": "|".join(batch),
            "props": "labels|descriptions|claims",
            "languages": "vi|en",
            "format": "json",
        }
        try:
            resp = requests.get(WIKIDATA_API_URL, params=params, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json().get("entities", {})
            entities.update({key: value for key, value in data.items() if isinstance(value, dict)})
        except requests.RequestException:
            continue
        finally:
            time.sleep(REQUEST_INTERVAL)
    return entities


def get_entity_label(entity: dict[str, Any]) -> str | None:
    labels = entity.get("labels", {})
    for lang in ("vi", "en"):
        if lang in labels:
            value = labels[lang].get("value")
            if value:
                return value
    if labels:
        return next(iter(labels.values())).get("value")
    return None


def get_entity_description(entity: dict[str, Any]) -> str | None:
    descriptions = entity.get("descriptions", {})
    for lang in ("vi", "en"):
        if lang in descriptions:
            value = descriptions[lang].get("value")
            if value:
                return value
    if descriptions:
        return next(iter(descriptions.values())).get("value")
    return None


def get_claim_ids(entity: dict[str, Any], prop: str) -> list[str]:
    ids: list[str] = []
    for claim in entity.get("claims", {}).get(prop, []):
        mainsnak = claim.get("mainsnak", {})
        datavalue = mainsnak.get("datavalue")
        if not datavalue:
            continue
        value = datavalue.get("value")
        if isinstance(value, dict):
            entity_id = value.get("id")
            if entity_id:
                ids.append(entity_id)
    return ids


def get_claim_first_datavalue(entity: dict[str, Any], prop: str) -> dict[str, Any] | None:
    claims = entity.get("claims", {}).get(prop, [])
    if not claims:
        return None
    mainsnak = claims[0].get("mainsnak", {})
    datavalue = mainsnak.get("datavalue")
    if not datavalue:
        return None
    value = datavalue.get("value")
    if isinstance(value, dict):
        return value
    return None


def classify_admin_entity(entity: dict[str, Any]) -> str | None:
    label = (get_entity_label(entity) or "").lower()
    description = (get_entity_description(entity) or "").lower()
    text = f"{label} {description}".strip()

    instance_ids = set(get_claim_ids(entity, "P31"))

    if instance_ids & CITY_INSTANCE_IDS:
        return "city"
    if instance_ids & PROVINCE_INSTANCE_IDS:
        return "province"
    if instance_ids & DISTRICT_INSTANCE_IDS:
        return "district"

    if any(keyword in text for keyword in PROVINCE_KEYWORDS):
        return "province"
    if any(keyword in text for keyword in CITY_KEYWORDS):
        return "city"
    if any(keyword in text for keyword in DISTRICT_KEYWORDS):
        return "district"

    return None


def choose_city_province_from_entities(entities: dict[str, dict[str, Any]]) -> tuple[str | None, str | None]:
    city = None
    province = None
    fallback_city = None

    for entity in entities.values():
        classification = classify_admin_entity(entity)
        label = get_entity_label(entity)
        if not label:
            continue
        if classification == "city" and city is None:
            city = label
        elif classification == "province" and province is None:
            province = label
        elif classification == "district" and fallback_city is None:
            fallback_city = label

    if city is None and fallback_city is not None:
        city = fallback_city

    if province is None and city in CENTRALLY_RUN_CITIES:
        province = city

    return city, province


def fetch_wikidata_location(title: str) -> tuple[str | None, str | None, str | None, float | None, float | None]:
    entity_id = wikipedia_title_to_wikidata_id(title)
    if not entity_id:
        return None, None, None, None, None

    entities = fetch_wikidata_entities([entity_id])
    entity = entities.get(entity_id)
    if not entity:
        return None, None, None, None, None

    country_ids = get_claim_ids(entity, "P17")
    admin_ids = get_claim_ids(entity, "P131")

    related_ids = set(admin_ids + country_ids)
    admin_entities = fetch_wikidata_entities(related_ids - {entity_id})

    city, province = choose_city_province_from_entities(
        {entity_id: entity, **admin_entities}
    )

    country = None
    for country_id in country_ids:
        country_entity = admin_entities.get(country_id)
        if not country_entity:
            continue
        country = get_entity_label(country_entity)
        if country:
            break

    coord_value = get_claim_first_datavalue(entity, "P625")
    latitude = None
    longitude = None
    if coord_value:
        latitude = coord_value.get("latitude")
        longitude = coord_value.get("longitude")

    return country, city, province, latitude, longitude


def process_location_task(args: tuple[int, str, str]) -> LocationResult:
    idx, name, page_fragment = args
    title = unquote(page_fragment)
    wikidata_country, wd_city, wd_province, wd_lat, wd_lon = fetch_wikidata_location(title)

    html = fetch_page_html(title)
    info = extract_infobox(html) if html else {}
    segments = detect_segments(info)
    inferred_country = detect_country(info, segments)
    inferred_city = detect_city(info, segments)
    inferred_province = detect_province(info, segments, inferred_city)

    lat, lon = fetch_coordinates(title)

    country = wikidata_country or inferred_country or "Việt Nam"
    if country and country.lower() in {"vietnam", "việt nam"}:
        country = "Việt Nam"
    city = inferred_city or wd_city
    province = inferred_province or wd_province
    latitude = lat if lat is not None else wd_lat
    longitude = lon if lon is not None else wd_lon

    if province is None and city in CENTRALLY_RUN_CITIES:
        province = city

    return LocationResult(
        name=name,
        page=title,
        country=country,
        city=city,
        province=province,
        latitude=latitude,
        longitude=longitude,
        error=None if html else "Không lấy được infobox",
    )


def crawl_locations(df: pd.DataFrame) -> list[LocationResult]:
    tasks = [
        (idx, row.get("name"), row.get("page"))
        for idx, row in df.reset_index(drop=True).iterrows()
        if isinstance(row.get("name"), str) and isinstance(row.get("page"), str)
    ]
    if not tasks:
        return []

    processes = min(MAX_PROCESSES, mp.cpu_count())
    print(
        f"Đang thu thập vị trí cho {len(tasks)} trường đại học với {processes} tiến trình..."
    )
    results: list[LocationResult] = []
    with mp.Pool(processes=processes) as pool:
        for result in pool.imap_unordered(process_location_task, tasks):
            results.append(result)
            print(
                f" -> {result.name}: city={result.city!r}, province={result.province!r}, "
                f"lat/lon=({result.latitude}, {result.longitude})"
            )
    return results


def main() -> None:
    start = time.time()
    df = read_universities()
    results = crawl_locations(df)
    data = [item.to_dict() for item in results]
    df_out = pd.DataFrame(data)
    df_out = df_out.sort_values("name").reset_index(drop=True)
    df_out.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    sample = df_out.head(10).to_dict(orient="records")
    print(json.dumps(sample, ensure_ascii=False, indent=2))
    print(f"Đã lưu {len(df_out)} bản ghi vào {OUTPUT_CSV}")
    elapsed = time.time() - start
    print(f"Hoàn thành trong {elapsed:.1f}s")


if __name__ == "__main__":
    main()
