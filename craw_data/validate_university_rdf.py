from __future__ import annotations

from collections import Counter
from pathlib import Path

from rdflib import Graph, Namespace, RDF, OWL, URIRef

VN = Namespace('http://example.org/vnuniversity#')
GEO = Namespace('http://www.w3.org/2003/01/geo/wgs84_pos#')
XSD = Namespace('http://www.w3.org/2001/XMLSchema#')

TTL_PATH = Path('vietnam_university_knowledge_graph.ttl')


def load_graph() -> Graph:
    if not TTL_PATH.exists():
        raise FileNotFoundError(f'Không tìm thấy file {TTL_PATH}')
    graph = Graph()
    graph.parse(TTL_PATH, format='turtle')
    return graph


def count_instances(graph: Graph, class_uri: URIRef) -> int:
    return sum(1 for _ in graph.triples((None, RDF.type, class_uri)))


def ensure_property(graph: Graph, subject: URIRef, predicate: URIRef) -> bool:
    return any(True for _ in graph.triples((subject, predicate, None)))


def validate_graph(graph: Graph) -> None:
    errors: list[str] = []

    university_count = count_instances(graph, VN.University)
    lecturer_count = count_instances(graph, VN.Lecturer)
    location_count = count_instances(graph, VN.Location)

    if university_count == 0:
        errors.append('Không tìm thấy instance vn:University nào.')
    if location_count == 0:
        errors.append('Không tìm thấy instance vn:Location nào.')

    for uni, _, _ in graph.triples((None, RDF.type, VN.University)):
        if not ensure_property(graph, uni, VN.name):
            errors.append(f'{uni} thiếu thuộc tính vn:name.')
        if not ensure_property(graph, uni, VN.wikipediaPage):
            errors.append(f'{uni} thiếu thuộc tính vn:wikipediaPage.')
        same_as_links = list(graph.objects(uni, OWL.sameAs))
        if len(same_as_links) < 2:
            errors.append(f'{uni} thiếu liên kết owl:sameAs (cần cả VI/EN DBpedia).')
        if not ensure_property(graph, uni, VN.locatedAt):
            errors.append(f'{uni} thiếu quan hệ vn:locatedAt tới Location.')

    for loc, _, _ in graph.triples((None, RDF.type, VN.Location)):
        if not ensure_property(graph, loc, VN.ofUniversity):
            errors.append(f'{loc} thiếu thuộc tính vn:ofUniversity.')
        lat_values = list(graph.objects(loc, GEO.lat))
        lon_values = list(graph.objects(loc, GEO.long))
        if lat_values and len(lat_values) != len(lon_values):
            errors.append(f'{loc} có lat/long không đồng bộ.')

    for lect, _, _ in graph.triples((None, RDF.type, VN.Lecturer)):
        if not ensure_property(graph, lect, VN.fullName):
            errors.append(f'{lect} thiếu vn:fullName.')
        universities = list(graph.objects(lect, VN.employedBy))
        if not universities:
            errors.append(f'{lect} không liên kết tới vn:University nào qua vn:employedBy.')

    if errors:
        print('❌ Phát hiện lỗi trong đồ thị:')
        for msg in errors:
            print(f' - {msg}')
    else:
        print('✅ Đồ thị RDF hợp lệ theo các kiểm tra cơ bản.')
        print(f'  • Universities: {university_count}')
        print(f'  • Lecturers:   {lecturer_count}')
        print(f'  • Locations:   {location_count}')

        sample_universities = list(graph.subjects(RDF.type, VN.University))[:5]
        print('\nVí dụ 5 trường đầu tiên:')
        for uni in sample_universities:
            name = next(graph.objects(uni, VN.name), None)
            city = next(graph.objects(uni, VN.locatedAt), None)
            print(f' - {uni.split("#")[-1]} ({name}) -> location: {city}')


if __name__ == '__main__':
    graph = load_graph()
    validate_graph(graph)
