from __future__ import annotations

import math
import re
import unicodedata
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import unquote

import pandas as pd
import unicodedata, re  # đảm bảo có import

# =========================
# Paths & Constants
# =========================
BASE_DIR = Path('./craw_data')
UNIVERSITY_DETAILS_CSV = BASE_DIR / 'vietnam_universities_details.csv'
UNIVERSITY_LOCATIONS_CSV = BASE_DIR / 'vietnam_university_locations.csv'
UNIVERSITY_LECTURERS_CSV = BASE_DIR / 'vietnam_university_lecturers.csv'
UNIVERSITY_LECTURER_LINKS_CSV = BASE_DIR / 'vietnam_university_lecturer_links.csv'
OUTPUT_TTL = BASE_DIR / 'vietnam_university_knowledge_graph.ttl'

# Chỉ yêu cầu tối thiểu; các cột khác là tùy chọn
REQUIRED_DETAILS_COLS = {'name', 'page'}
REQUIRED_LOCATIONS_COLS_MIN = {'name', 'page'}
# lecturers/links: chỉ yêu cầu 'page' / cặp page; cột tên, ngày sinh... là tùy chọn
REQUIRED_LECTURERS_COLS_MIN = {'page'}
REQUIRED_LINKS_COLS = {'lecturerPage', 'universityPage'}

# =========================
# Regex helpers
# =========================
YEAR_PATTERN = re.compile(r'(1[89]\d{2}|20\d{2})')
INTEGER_PATTERN = re.compile(r'\d+')
# \w: letters/digits/_ (Unicode-aware trong Python)
UNICODE_SAFE_PATTERN = re.compile(r'[^\w]+', re.UNICODE)

PREFIXES: List[str] = [
    '@prefix vio:   <http://vi.dbpedia.org/ontology/> .',
    '@prefix vres:  <http://vi.dbpedia.org/resource/> .',
    '@prefix dbo:   <http://dbpedia.org/ontology/> .',
    '@prefix dbr:   <http://dbpedia.org/resource/> .',
    '@prefix schema:<http://schema.org/> .',
    '@prefix rdfs:  <http://www.w3.org/2000/01/rdf-schema#> .',
    '@prefix owl:   <http://www.w3.org/2002/07/owl#> .',
    '@prefix xsd:   <http://www.w3.org/2001/XMLSchema#> .',
    '@prefix wgs84: <http://www.w3.org/2003/01/geo/wgs84_pos#> .',
    '@prefix foaf:  <http://xmlns.com/foaf/0.1/> .',
    '',
]

def safe_identifier(prefix: str, text: str) -> str:
    if text is None:
        text = ''
    text = unicodedata.normalize('NFC', str(text))
    # Giữ chữ/số Unicode + '_' ; thay ký tự khác bằng '_'
    cleaned = ''.join(ch if (ch.isalnum() or ch == '_') else '_' for ch in text)
    cleaned = re.sub(r'_+', '_', cleaned).strip('_')
    if not cleaned or cleaned[0].isdigit():
        cleaned = '_' + cleaned
    return f'{prefix}_{cleaned}'

# =========================
# IO helpers
# =========================
def load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f'Không tìm thấy file {path}')
    return pd.read_csv(path, encoding='utf-8-sig')

def ensure_required(df: pd.DataFrame, required: Set[str], df_name: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise KeyError(f'{df_name} thiếu cột bắt buộc: {missing}')

def ensure_columns_exist(df: pd.DataFrame, cols: List[str]) -> pd.DataFrame:
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df

# =========================
# Value helpers
# =========================
def to_optional(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    return text or None

def escape_literal(value: str) -> str:
    return (
        value
        .replace('\\', '\\\\')
        .replace('"', '\\"')
        .replace('\n', '\\n')
        .replace('\r', '\\r')
    )

def literal_vi(value: str) -> str:
    return f'"{escape_literal(value)}"@vi'

def literal_string(value: str) -> str:
    return f'"{escape_literal(value)}"'

def literal_typed(value: str, datatype: str) -> str:
    return f'"{escape_literal(value)}"^^{datatype}'

def slugify(value: str, suffix: Optional[str] = None) -> str:
    """
    Tạo slug an toàn cho phần local-name của IRI.
    - Chuẩn hoá Unicode (NFC)
    - Thay ký tự lạ thành '_', nén '_' lặp, trim đầu/cuối
    - Nếu rỗng hoặc bắt đầu bằng số => thêm '_' đầu
    """
    if not value:
        base = 'Resource'
    else:
        value = unicodedata.normalize('NFC', str(value))
        base = UNICODE_SAFE_PATTERN.sub('_', value).strip('_')
        if not base:
            base = 'Resource'
        if base[0].isdigit():
            base = '_' + base
    if suffix:
        base = f'{base}_{suffix}'
    return base

def parse_year(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = YEAR_PATTERN.search(text)
    return m.group(0) if m else None

def parse_integer(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    digits = ''.join(ch for ch in str(text) if ch.isdigit())
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None

def parse_float(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, float):
        return None if math.isnan(value) else value
    text = str(value).strip()
    if not text:
        return None
    text = text.replace(',', '.')
    try:
        return float(text)
    except ValueError:
        return None

# =========================
# Graph builder
# =========================
class GraphBuilder:
    def __init__(self) -> None:
        self.subject_predicates: 'OrderedDict[str, List[str]]' = OrderedDict()
        self.country_cache: Dict[str, str] = {}
        self.province_cache: Dict[Tuple[str, Optional[str]], str] = {}
        self.city_cache: Dict[Tuple[str, Optional[str], Optional[str]], str] = {}

        # Counters (for logs)
        self.n_universities = 0
        self.n_academics = 0
        self.n_places = 0
        self.n_links_sameas = 0

    def add_predicate(self, subject: str, predicate: str) -> None:
        preds = self.subject_predicates.setdefault(subject, [])
        if predicate not in preds:
            preds.append(predicate)

    # ---------- Place helpers ----------
    # Country: ontology không có lớp Country → dùng Place
    def ensure_country(self, name: str) -> str:
        name = name.strip()
        if name in self.country_cache:
            return self.country_cache[name]
        uri = f'vres:{slugify(name)}'
        self.add_predicate(uri, 'a vio:Place')
        self.add_predicate(uri, f'rdfs:label {literal_vi(name)}')
        self.country_cache[name] = uri
        self.n_places += 1
        return uri

    def ensure_province(self, name: str, country_uri: Optional[str]) -> str:
        key = (name, country_uri)
        if key in self.province_cache:
            return self.province_cache[key]
        uri = f'vres:{slugify(name)}'
        self.add_predicate(uri, 'a vio:Province')
        self.add_predicate(uri, f'rdfs:label {literal_vi(name)}')
        if country_uri:
            self.add_predicate(uri, f'vio:isPartOf {country_uri}')
            self.add_predicate(country_uri, f'vio:hasPart {uri}')
        self.province_cache[key] = uri
        self.n_places += 1
        return uri

    def ensure_city(self, name: str, province_uri: Optional[str], country_uri: Optional[str]) -> str:
        key = (name, province_uri, country_uri)
        if key in self.city_cache:
            return self.city_cache[key]
        uri = f'vres:{slugify(name)}'
        self.add_predicate(uri, 'a vio:City')
        self.add_predicate(uri, f'rdfs:label {literal_vi(name)}')
        target = province_uri or country_uri
        if target:
            self.add_predicate(uri, f'vio:isPartOf {target}')
            self.add_predicate(target, f'vio:hasPart {uri}')
        self.city_cache[key] = uri
        self.n_places += 1
        return uri

    # Campus là một Place cụ thể (node riêng để giữ toạ độ)
    def ensure_campus_location(
        self,
        page: str,
        name: str,
        city_uri: Optional[str],
        province_uri: Optional[str],
        country_uri: Optional[str],
        latitude: Optional[float],
        longitude: Optional[float],
    ) -> str:
        uri = f'vres:{slugify(page, "Campus")}'
        if uri not in self.subject_predicates:
            self.add_predicate(uri, 'a vio:Place')
            self.add_predicate(uri, f'rdfs:label {literal_vi(name)}')
            target = city_uri or province_uri or country_uri
            if target:
                self.add_predicate(uri, f'vio:isPartOf {target}')
                self.add_predicate(target, f'vio:hasPart {uri}')
            self.n_places += 1
        # toạ độ theo xsd:decimal
        if latitude is not None:
            self.add_predicate(uri, f'vio:latitude {literal_typed(f"{latitude:.6f}", "xsd:decimal")}')
        if longitude is not None:
            self.add_predicate(uri, f'vio:longitude {literal_typed(f"{longitude:.6f}", "xsd:decimal")}')
        return uri

    # ---------- University ----------
    def add_university(self, row: pd.Series) -> Optional[str]:
        name = to_optional(row.get('name'))
        page = to_optional(row.get('page'))
        if not name or not page:
            return None

        uni_uri = f'vres:{slugify(page)}'
        self.add_predicate(uni_uri, 'a vio:University')
        self.add_predicate(uni_uri, f'rdfs:label {literal_vi(name)}')
        self.add_predicate(uni_uri, f'schema:about {literal_string(page)}')

        short_name = to_optional(row.get('shortName'))
        if short_name:
            self.add_predicate(uni_uri, f'vio:shortName {literal_string(short_name)}')

        founding_year_raw = to_optional(row.get('foundingYearOrg'))
        founding_year = parse_year(founding_year_raw)
        if founding_year:
            self.add_predicate(uni_uri, f'vio:foundingYearOrg {literal_typed(founding_year, "xsd:gYear")}')

        homepage = to_optional(row.get('homepageOrg')) or to_optional(row.get('homepageEdu'))
        if homepage:
            cleaned = homepage.replace(' ', '')
            if not cleaned.startswith(('http://', 'https://')):
                cleaned = 'https://' + cleaned
            self.add_predicate(uni_uri, f'vio:homepageOrg <{cleaned}>')

        academic_staff = parse_integer(to_optional(row.get('academicStaffSize')))
        if academic_staff is not None:
            self.add_predicate(uni_uri, f'vio:academicStaffSize {literal_typed(str(academic_staff), "xsd:integer")}')

        number_students = parse_integer(to_optional(row.get('numberOfStudents')))
        if number_students is not None:
            self.add_predicate(uni_uri, f'vio:numberOfStudents {literal_typed(str(number_students), "xsd:integer")}')

        # Head of university: tạo cá nhân Academic nếu có tên
        head_name = to_optional(row.get('headOfUniversity'))
        if head_name:
            head_uri = f'vres:{slugify(head_name)}'
            self.add_predicate(head_uri, 'a vio:Academic')
            self.add_predicate(head_uri, f'rdfs:label {literal_vi(head_name)}')
            self.add_predicate(uni_uri, f'vio:headOfUniversity {head_uri}')
            self.add_predicate(head_uri, f'vio:isHeadOf {uni_uri}')
            self.n_academics += 1

        # sameAs (tạm: map dbr theo slug page nếu có)
        slug = slugify(page)
        if slug and slug != 'Resource':
            self.add_predicate(uni_uri, f'owl:sameAs dbr:{slug}')
            self.n_links_sameas += 1

        # Location context
        country = to_optional(row.get('country'))
        province = to_optional(row.get('province'))
        city = to_optional(row.get('city'))
        latitude = parse_float(row.get('latitude'))
        longitude = parse_float(row.get('longitude'))

        country_uri = self.ensure_country(country) if country else None
        province_uri = self.ensure_province(province, country_uri) if province else None
        city_uri = self.ensure_city(city, province_uri, country_uri) if city else None

        # Quan hệ đặc thù theo ontology
        if city_uri:
            self.add_predicate(uni_uri, f'vio:locatedInCity {city_uri}')
        if province_uri:
            self.add_predicate(uni_uri, f'vio:locatedInProvince {province_uri}')

        # Campus node (giữ toạ độ)
        campus_uri = self.ensure_campus_location(
            page=page,
            name=f'Cơ sở {name}',
            city_uri=city_uri,
            province_uri=province_uri,
            country_uri=country_uri,
            latitude=latitude,
            longitude=longitude,
        )
        self.add_predicate(uni_uri, f'vio:location {campus_uri}')

        self.n_universities += 1
        return uni_uri

    # ---------- Lecturer ----------
    def add_lecturer(
        self,
        row: pd.Series,
        lecturer_universities: Dict[str, Set[str]],
        page_to_uri: Dict[str, str],
    ) -> None:
        page = to_optional(row.get('page'))
        # tên có thể ở 'Lecturer' hoặc 'fullName'
        lecturer_label = to_optional(row.get('Lecturer')) or to_optional(row.get('fullName'))
        if not page or not lecturer_label:
            return

        associated_pages = lecturer_universities.get(page, set())
        associated_uris = [page_to_uri[p] for p in associated_pages if p in page_to_uri]
        if not associated_uris:
            return

        lecturer_uri = f'vres:{slugify(page)}'
        self.add_predicate(lecturer_uri, 'a vio:Academic')
        self.add_predicate(lecturer_uri, f'rdfs:label {literal_vi(lecturer_label)}')
        self.add_predicate(lecturer_uri, f'schema:about {literal_string(page)}')

        birth_date = to_optional(row.get('birthDate'))
        if birth_date and re.fullmatch(r'\d{4}-\d{2}-\d{2}', birth_date):
            self.add_predicate(lecturer_uri, f'vio:birthDate {literal_typed(birth_date, "xsd:date")}')

        nationality = to_optional(row.get('nationality'))
        if nationality:
            country_uri = self.ensure_country(nationality)
            self.add_predicate(lecturer_uri, f'vio:nationality {country_uri}')

        for uni_uri in associated_uris:
            self.add_predicate(lecturer_uri, f'vio:employedBy {uni_uri}')
            self.add_predicate(uni_uri, f'vio:employs {lecturer_uri}')

        slug = slugify(page)
        if slug and slug != 'Resource':
            self.add_predicate(lecturer_uri, f'owl:sameAs dbr:{slug}')
            self.n_links_sameas += 1

        self.n_academics += 1

# =========================
# Data preparation
# =========================
def prepare_data() -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Set[str]]]:
    details_df = load_csv(UNIVERSITY_DETAILS_CSV)
    locations_df = load_csv(UNIVERSITY_LOCATIONS_CSV)

    ensure_required(details_df, REQUIRED_DETAILS_COLS, 'details_df')
    ensure_required(locations_df, REQUIRED_LOCATIONS_COLS_MIN, 'locations_df')

    # Bổ sung cột tuỳ chọn nếu thiếu để code phía sau không lỗi
    locations_df = ensure_columns_exist(
        locations_df,
        ['country', 'province', 'city', 'latitude', 'longitude']
    )

    details_df['page'] = details_df['page'].astype(str)
    locations_df['page'] = locations_df['page'].astype(str)

    university_df = details_df.merge(
        locations_df,
        on=['name', 'page'],
        how='left',
        suffixes=('', '_loc'),
    ).drop_duplicates(subset=['page'])

    # Lecturers & links (tuỳ chọn)
    if UNIVERSITY_LECTURERS_CSV.exists():
        lecturers_df = load_csv(UNIVERSITY_LECTURERS_CSV)
        ensure_required(lecturers_df, REQUIRED_LECTURERS_COLS_MIN, 'lecturers_df')
        lecturers_df['page'] = lecturers_df['page'].astype(str)
    else:
        lecturers_df = pd.DataFrame(columns=['page'])

    if UNIVERSITY_LECTURER_LINKS_CSV.exists():
        lecturer_links_df = load_csv(UNIVERSITY_LECTURER_LINKS_CSV)
        ensure_required(lecturer_links_df, REQUIRED_LINKS_COLS, 'lecturer_links_df')
        lecturer_links_df['lecturerPage'] = lecturer_links_df['lecturerPage'].astype(str)
        lecturer_links_df['universityPage'] = lecturer_links_df['universityPage'].astype(str)
        lecturer_links_df['universityPageDecoded'] = lecturer_links_df['universityPage'].apply(unquote)
    else:
        lecturer_links_df = pd.DataFrame(columns=['lecturerPage', 'universityPage', 'universityPageDecoded'])

    lecturer_to_universities: Dict[str, Set[str]] = {}
    for _, row in lecturer_links_df.iterrows():
        lecturer_page = row.get('lecturerPage')
        university_page = row.get('universityPageDecoded')
        if lecturer_page and university_page:
            lecturer_to_universities.setdefault(lecturer_page, set()).add(university_page)

    return university_df, lecturers_df, lecturer_to_universities

# =========================
# TTL rendering
# =========================
def render_block(subject: str, predicates: List[str]) -> str:
    if not predicates:
        return ''
    lines = [f'{subject} {predicates[0]}']
    for predicate in predicates[1:]:
        lines.append(f'    {predicate}')
    # Đảm bảo dấu chấm kết thúc
    if lines[-1].endswith(';'):
        lines[-1] = lines[-1][:-1] + ' .'
    else:
        lines[-1] = lines[-1] + ' .'
    return ' ;\n'.join(lines) + '\n'

def build_graph() -> str:
    university_df, lecturers_df, lecturer_map = prepare_data()
    builder = GraphBuilder()

    page_to_uri: Dict[str, str] = {}
    for _, row in university_df.iterrows():
        uri = builder.add_university(row)
        if uri:
            page_to_uri[row['page']] = uri

    for _, row in lecturers_df.iterrows():
        builder.add_lecturer(row, lecturer_map, page_to_uri)

    # Ổn định thứ tự xuất theo subject
    subjects_sorted = sorted(builder.subject_predicates.keys())
    blocks = [render_block(s, builder.subject_predicates[s]) for s in subjects_sorted]
    ttl_content = '\n'.join(PREFIXES + blocks)

    # Log nhỏ
    print(
        f'Built graph: universities={builder.n_universities}, '
        f'academics={builder.n_academics}, places={builder.n_places}, '
        f'sameAs_links={builder.n_links_sameas}'
    )
    return ttl_content

def main() -> None:
    ttl_content = build_graph()
    OUTPUT_TTL.write_text(ttl_content, encoding='utf-8')
    print(f'Generated Turtle file at {OUTPUT_TTL} (lines: {ttl_content.count("\\n")})')

if __name__ == '__main__':
    main()
