from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote, unquote

import pandas as pd
import unicodedata


BASE_DIR = Path('.')
UNIVERSITY_DETAILS_CSV = BASE_DIR / 'vietnam_universities_details.csv'
UNIVERSITY_LOCATIONS_CSV = BASE_DIR / 'vietnam_university_locations.csv'
UNIVERSITY_LECTURERS_CSV = BASE_DIR / 'vietnam_university_lecturers.csv'
UNIVERSITY_LECTURER_LINKS_CSV = BASE_DIR / 'vietnam_university_lecturer_links.csv'
OUTPUT_TTL = BASE_DIR / 'vietnam_university_knowledge_graph.ttl'

VN_NS = 'http://example.org/vnuniversity#'
DBPEDIA_VI = 'https://vi.dbpedia.org/resource/'
DBPEDIA_EN = 'https://dbpedia.org/resource/'

SAFE_PATTERN = re.compile(r'[^A-Za-z0-9]+')


def safe_identifier(prefix: str, value: str) -> str:
    if not value:
        return f'{prefix}_unknown'
    # Chuẩn hóa Unicode dạng NFKC để gộp ký tự tổ hợp
    text = unicodedata.normalize("NFKC", value)
    # Thay khoảng trắng và dấu nối bằng gạch dưới
    text = re.sub(r'[\s\-–—]+', '_', text)
    # Loại bỏ các ký tự không an toàn cho Turtle prefix (giữ lại chữ và số Unicode)
    text = re.sub(r'[^0-9\p{L}_]', '', text, flags=re.UNICODE)
    # Bỏ bớt gạch dưới thừa
    text = text.strip('_')
    if not text:
        text = 'unknown'
    return f'{prefix}_{text}'



def load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f'Không tìm thấy file {path}')
    return pd.read_csv(path, encoding='utf-8-sig')


def to_optional(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    return text or None


def normalise_homepage(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    cleaned = url.replace(' ', '')
    if not cleaned:
        return None
    if not cleaned.startswith(('http://', 'https://')):
        cleaned = 'https://' + cleaned
    return cleaned


def normalise_numeric(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return text
    if value.is_integer():
        return str(int(value))
    return str(value)


def escape_literal(value: str) -> str:
    return (
        value
        .replace('\\', '\\\\')
        .replace('"', '\\"')
        .replace('\n', '\\n')
        .replace('\r', '\\r')
    )


def format_literal(value: str, datatype: Optional[str] = None, lang: Optional[str] = None) -> str:
    lit = f'"{escape_literal(value)}"'
    if lang:
        lit += f'@{lang}'
    if datatype:
        lit += f'^^{datatype}'
    return lit


def build_dbpedia_links(page: str) -> Tuple[str, str]:
    slug = quote(page.replace(' ', '_'))
    return f'<{DBPEDIA_VI}{slug}>', f'<{DBPEDIA_EN}{slug}>'


def prepare_university_dataframe() -> pd.DataFrame:
    details_df = load_csv(UNIVERSITY_DETAILS_CSV)
    locations_df = load_csv(UNIVERSITY_LOCATIONS_CSV)

    details_df['page'] = details_df['page'].astype(str)
    locations_df['page'] = locations_df['page'].astype(str)

    merged = details_df.merge(
        locations_df,
        on=['name', 'page'],
        how='left',
        suffixes=('', '_loc'),
    )
    merged = merged.drop_duplicates(subset=['page'])
    return merged


def prepare_academic_data() -> Tuple[pd.DataFrame, Dict[str, Set[str]]]:
    """Đọc danh sách Academic (trước gọi là Lecturer) + map Academic↔University (qua page)."""
    academics_df = load_csv(UNIVERSITY_LECTURERS_CSV)
    links_df = load_csv(UNIVERSITY_LECTURER_LINKS_CSV)

    academics_df['page'] = academics_df['page'].astype(str)
    links_df['lecturerPage'] = links_df['lecturerPage'].astype(str)
    links_df['universityPage'] = links_df['universityPage'].astype(str)
    links_df['universityPageDecoded'] = links_df['universityPage'].apply(unquote)

    academic_to_universities: Dict[str, Set[str]] = {}
    for _, row in links_df.iterrows():
        ap = row['lecturerPage']
        up = row['universityPageDecoded']
        if ap and up:
            academic_to_universities.setdefault(ap, set()).add(up)

    return academics_df, academic_to_universities


def render_prefixes() -> List[str]:
    return [
        '@prefix vn:   <http://example.org/vnuniversity#> .',
        '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .',
        '@prefix geo:  <http://www.w3.org/2003/01/geo/wgs84_pos#> .',
        '@prefix owl:  <http://www.w3.org/2002/07/owl#> .',
        '@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .',
        '',
    ]


def render_block(subject: str, predicates: List[str]) -> str:
    if not predicates:
        return ''
    lines = [f'{subject} {predicates[0]}']
    for predicate in predicates[1:]:
        lines.append(f'    {predicate}')
    if lines[-1].endswith(';'):
        lines[-1] = lines[-1][:-1] + ' .'
    else:
        lines[-1] = lines[-1] + ' .'
    return ' ;\n'.join(lines) + '\n'


def build_graph() -> str:
    university_df = prepare_university_dataframe()
    academics_df, academic_to_university_pages = prepare_academic_data()

    subject_predicates: Dict[str, List[str]] = {}
    page_to_university_uri: Dict[str, str] = {}
    city_nodes: Dict[str, str] = {}
    province_nodes: Dict[str, str] = {}

    def add_predicate(subject: str, predicate: str) -> None:
        subject_predicates.setdefault(subject, []).append(predicate)

    # ---------- Universities ----------
    for _, row in university_df.iterrows():
        name = to_optional(row.get('name'))
        page = to_optional(row.get('page'))
        if not name or not page:
            continue

        uni_id = safe_identifier('University', page)
        uni_uri = f'vn:{uni_id}'
        page_to_university_uri[page] = uni_uri

        preds: List[str] = []
        preds.append('a vn:University')
        preds.append(f'vn:name {format_literal(name)}')
        preds.append(f'vn:wikipediaPage {format_literal(page)}')

        short_name = to_optional(row.get('shortName'))
        if short_name:
            preds.append(f'vn:shortName {format_literal(short_name)}')

        founding_year = normalise_numeric(to_optional(row.get('foundingYearOrg')))
        if founding_year:
            preds.append(f'vn:foundingYearOrg {format_literal(founding_year, "xsd:gYear")}')

        homepage = normalise_homepage(to_optional(row.get('homepageOrg')))
        if homepage:
            preds.append(f'vn:homepageOrg <{homepage}>')

        academic_staff = normalise_numeric(to_optional(row.get('academicStaffSize')))
        if academic_staff:
            preds.append(f'vn:academicStaffSize {format_literal(academic_staff, "xsd:integer")}')

        number_students = normalise_numeric(to_optional(row.get('numberOfStudents')))
        if number_students:
            preds.append(f'vn:numberOfStudents {format_literal(number_students, "xsd:integer")}')

        # headOfUniversity: tạo IRI Academic nếu chỉ có tên
        head_name = to_optional(row.get('headOfUniversity'))
        if head_name:
            head_id = safe_identifier('Academic', head_name)
            head_uri = f'vn:{head_id}'
            preds.append(f'vn:headOfUniversity {head_uri}')
            # đảm bảo node Academic tồn tại & có tên
            add_predicate(head_uri, 'a vn:Academic')
            add_predicate(head_uri, f'vn:fullName {format_literal(head_name)}')
            add_predicate(head_uri, f'rdfs:label {format_literal(head_name, lang="vi")}')

        # owl:sameAs (vi/en DBpedia) dựa theo page
        vi_link, en_link = build_dbpedia_links(page)
        preds.append(f'owl:sameAs {vi_link}')
        preds.append(f'owl:sameAs {en_link}')

        # Location links: city / province
        city = to_optional(row.get('city'))
        if city:
            city_id = city_nodes.setdefault(city, safe_identifier('City', city))
            city_uri = f'vn:{city_id}'
            preds.append(f'vn:locatedInCity {city_uri}')
            # vật hoá nút city một lần
            if f'{city_uri}' not in subject_predicates:
                add_predicate(city_uri, 'a vn:City')
                add_predicate(city_uri, f'rdfs:label {format_literal(city, lang="vi")}')

        province = to_optional(row.get('province'))
        if province:
            prov_id = province_nodes.setdefault(province, safe_identifier('Province', province))
            prov_uri = f'vn:{prov_id}'
            preds.append(f'vn:locatedInProvince {prov_uri}')
            if f'{prov_uri}' not in subject_predicates:
                add_predicate(prov_uri, 'a vn:Province')
                add_predicate(prov_uri, f'rdfs:label {format_literal(province, lang="vi")}')

        # Nếu có tọa độ (gắn trên một Place riêng) + liên kết bằng vn:location
        lat = row.get('latitude')
        lon = row.get('longitude')
        has_lat = lat is not None and not (isinstance(lat, float) and math.isnan(lat))
        has_lon = lon is not None and not (isinstance(lon, float) and math.isnan(lon))
        if has_lat or has_lon:
            place_id = safe_identifier('Place', page)
            place_uri = f'vn:{place_id}'
            preds.append(f'vn:location {place_uri}')
            add_predicate(place_uri, 'a vn:Place')
            add_predicate(place_uri, f'rdfs:label {format_literal(name + " – vị trí", lang="vi")}')
            if has_lat:
                add_predicate(place_uri, f'geo:lat {format_literal(f"{float(lat):.6f}", "xsd:float")}')
            if has_lon:
                add_predicate(place_uri, f'geo:long {format_literal(f"{float(lon):.6f}", "xsd:float")}')

        subject_predicates[uni_uri] = preds

    # ---------- Academics (employedBy) ----------
    for _, row in academics_df.iterrows():
        page = to_optional(row.get('page'))
        full_name = to_optional(row.get('Lecturer')) or to_optional(row.get('fullName'))
        if not page or not full_name:
            continue

        associated_pages = academic_to_university_pages.get(page, set())
        associated_uris = [
            page_to_university_uri[p]
            for p in associated_pages
            if p in page_to_university_uri
        ]
        if not associated_uris:
            continue

        ac_id = safe_identifier('Academic', page)
        ac_uri = f'vn:{ac_id}'

        preds: List[str] = []
        preds.append('a vn:Academic')
        preds.append(f'vn:fullName {format_literal(full_name)}')
        preds.append(f'rdfs:label {format_literal(full_name, lang="vi")}')
        preds.append(f'vn:wikipediaPage {format_literal(page)}')

        birth_date = to_optional(row.get('birthDate'))
        if birth_date:
            preds.append(f'vn:birthDate {format_literal(birth_date, "xsd:date")}')

        birth_place = to_optional(row.get('birthPlace'))
        if birth_place:
            # Với demo hiện giữ literal; nếu có bảng Place, có thể entity-link sang vn:City/vn:Province
            preds.append(f'vn:birthPlace {format_literal(birth_place)}')

        nationality = to_optional(row.get('nationality'))
        if nationality:
            preds.append(f'vn:nationality {format_literal(nationality)}')

        joined = ',\n        '.join(associated_uris)
        preds.append(f'vn:employedBy {joined}')

        vi_link, en_link = build_dbpedia_links(page)
        preds.append(f'owl:sameAs {vi_link}')
        preds.append(f'owl:sameAs {en_link}')

        subject_predicates[ac_uri] = preds

        # sinh chiều ngược: University → employs Academic
        for u in associated_uris:
            add_predicate(u, f'vn:employs {ac_uri}')

    # ---------- Render all ----------
    blocks: List[str] = []
    blocks.extend(render_prefixes())
    for subj, preds in subject_predicates.items():
        blocks.append(render_block(subj, preds))

    ttl_content = '\n'.join(blocks)
    return ttl_content


def main() -> None:
    ttl_content = build_graph()
    OUTPUT_TTL.write_text(ttl_content, encoding='utf-8')
    print(f'Generated Turtle at {OUTPUT_TTL} (lines: {ttl_content.count("\\n")})')


if __name__ == '__main__':
    main()
