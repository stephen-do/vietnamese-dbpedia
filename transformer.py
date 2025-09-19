from rdflib import Graph, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDF, RDFS, OWL, FOAF, XSD
import re


class VietnameseDBpediaTransformer:
    def __init__(self):
        self.graph = Graph()
        self.vdbp = Namespace("http://vi.dbpedia.org/resource/")
        self.vdbpo = Namespace("http://vi.dbpedia.org/ontology/")
        self.dbp = Namespace("http://dbpedia.org/ontology/")
        self.geo = Namespace("http://www.w3.org/2003/01/geo/wgs84_pos#")

        # Bind prefixes
        self.graph.bind("vdbp", self.vdbp)
        self.graph.bind("vdbpo", self.vdbpo)
        self.graph.bind("dbp", self.dbp)
        self.graph.bind("geo", self.geo)

    def create_uri(self, title):
        """Create clean URI from Vietnamese Wikipedia title"""
        # Remove diacritics for URI, but keep original for labels
        clean_title = re.sub(r'[^\w\s-]', '', title)
        clean_title = clean_title.replace(' ', '_')
        return self.vdbp[clean_title]

    def transform_article(self, article_data, infobox_data, categories):
        """Transform a single article into RDF triples"""
        title = article_data.get('title', '')
        uri = self.create_uri(title)

        # Basic properties
        self.graph.add((uri, RDFS.label, Literal(title, lang='vi')))
        self.graph.add((uri, RDF.type, self.vdbpo.VietnameseWikipediaArticle))

        # Add Wikipedia URL
        if 'fullurl' in article_data:
            self.graph.add((uri, FOAF.isPrimaryTopicOf, URIRef(article_data['fullurl'])))

        # Process categories
        self.process_categories(uri, categories)

        # Process infobox data
        if infobox_data:
            self.process_infobox(uri, infobox_data)

        # Process coordinates if available
        if 'coordinates' in article_data:
            self.process_coordinates(uri, article_data['coordinates'])

    def process_categories(self, uri, categories):
        """Process Wikipedia categories and map to ontology classes"""
        category_mapping = {
            'Tỉnh của Việt Nam': self.vdbpo.VietnameseProvince,
            'Thành phố trực thuộc trung ương': self.vdbpo.VietnameseProvince,
            'Nhân vật lịch sử Việt Nam': self.vdbpo.VietnameseHistoricalPerson,
            'Ẩm thực Việt Nam': self.vdbpo.VietnameseCuisine
        }

        for category in categories:
            cat_title = category.get('title', '').replace('Thể loại:', '')
            if cat_title in category_mapping:
                self.graph.add((uri, RDF.type, category_mapping[cat_title]))

    def process_infobox(self, uri, infobox_data):
        """Process infobox data into RDF properties"""
        property_mapping = {
            'tên': RDFS.label,
            'ngày sinh': self.dbp.birthDate,
            'nơi sinh': self.dbp.birthPlace,
            'diện tích': self.dbp.area,
            'dân số': self.dbp.population,
            'tọa độ': self.geo.lat
        }

        for key, value in infobox_data.items():
            if key in property_mapping:
                # Handle different data types
                if 'ngày' in key:
                    # Parse Vietnamese date format
                    parsed_date = self.parse_vietnamese_date(value)
                    if parsed_date:
                        self.graph.add((uri, property_mapping[key],
                                        Literal(parsed_date, datatype=XSD.date)))
                elif key in ['diện tích', 'dân số']:
                    # Extract numeric values
                    numeric_value = self.extract_number(value)
                    if numeric_value:
                        self.graph.add((uri, property_mapping[key],
                                        Literal(numeric_value, datatype=XSD.decimal)))
                else:
                    self.graph.add((uri, property_mapping[key],
                                    Literal(value, lang='vi')))

    def parse_vietnamese_date(self, date_string):
        """Parse Vietnamese date formats"""
        import datetime

        # Common Vietnamese date patterns
        patterns = [
            r'(\d{1,2})/(\d{1,2})/(\d{4})',  # DD/MM/YYYY
            r'(\d{1,2}) tháng (\d{1,2}) năm (\d{4})',  # DD tháng MM năm YYYY
            r'năm (\d{4})'  # năm YYYY
        ]

        for pattern in patterns:
            match = re.search(pattern, date_string)
            if match:
                try:
                    if len(match.groups()) == 3:
                        day, month, year = match.groups()
                        return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                    elif len(match.groups()) == 1:
                        year = match.groups()[0]
                        return f"{year}-01-01"
                except:
                    continue

        return None

    def extract_number(self, text):
        """Extract numeric values from Vietnamese text"""
        # Remove Vietnamese thousand separators and extract numbers
        cleaned = re.sub(r'[^\d,.]', '', text)
        cleaned = cleaned.replace(',', '')

        try:
            return float(cleaned)
        except:
            return None

    def process_coordinates(self, uri, coordinates):
        """Process coordinate data"""
        if coordinates:
            for coord in coordinates:
                if 'lat' in coord and 'lon' in coord:
                    self.graph.add((uri, self.geo.lat,
                                    Literal(coord['lat'], datatype=XSD.decimal)))
                    self.graph.add((uri, self.geo.long,
                                    Literal(coord['lon'], datatype=XSD.decimal)))