class VietnameseWikipediaAnalyzer:
    def __init__(self, extractor):
        self.extractor = extractor

    def analyze_categories(self):
        """Analyze Vietnamese Wikipedia categories for ontology mapping"""
        category_mapping = {
            # Geographic entities
            'Tỉnh của Việt Nam': 'vdbp:VietnameseProvince',
            'Thành phố trực thuộc trung ương': 'vdbp:VietnameseProvince',
            'Quận của Việt Nam': 'vdbp:VietnameseDistrict',
            'Huyện của Việt Nam': 'vdbp:VietnameseDistrict',
            'Xã của Việt Nam': 'vdbp:VietnameseCommune',

            # People
            'Nhân vật lịch sử Việt Nam': 'vdbp:VietnameseHistoricalPerson',
            'Danh nhân Việt Nam': 'vdbp:VietnamesePerson',
            'Hoàng đế Việt Nam': 'vdbp:VietnameseEmperor',

            # Culture
            'Ẩm thực Việt Nam': 'vdbp:VietnameseCuisine',
            'Lễ hội Việt Nam': 'vdbp:VietnameseFestival',
            'Di sản văn hóa Việt Nam': 'vdbp:VietnameseCulturalHeritage',

            # History
            'Triều đại Việt Nam': 'vdbp:VietnameseDynasty',
            'Chiến tranh Việt Nam': 'vdbp:VietnameseWar'
        }

        return category_mapping

    def map_infobox_templates(self):
        """Map Vietnamese infobox templates to ontology properties"""
        template_mapping = {
            'Thông tin người': {
                'tên': 'foaf:name',
                'ngày sinh': 'dbp:birthDate',
                'nơi sinh': 'dbp:birthPlace',
                'ngày mất': 'dbp:deathDate',
                'nơi mất': 'dbp:deathPlace',
                'nghề nghiệp': 'dbp:occupation',
                'quê quán': 'vdbp:queQuan'
            },
            'Thông tin địa danh': {
                'tên': 'rdfs:label',
                'diện tích': 'dbp:area',
                'dân số': 'dbp:population',
                'tọa độ': 'geo:lat',
                'múi giờ': 'dbp:timeZone'
            },
            'Thông tin sự kiện': {
                'tên': 'rdfs:label',
                'thời gian': 'dbp:date',
                'địa điểm': 'dbp:location',
                'kết quả': 'dbp:result'
            }
        }

        return template_mapping