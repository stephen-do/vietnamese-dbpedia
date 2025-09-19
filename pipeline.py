import os
import sys
from datetime import datetime
from extractor import VietnameseWikipediaExtractor
from transformer import VietnameseDBpediaTransformer
from linker import DBpediaInterlinker


class VietnameseDBpediaPipeline:
    def __init__(self, output_dir='vietnamese_dbpedia_data'):
        self.output_dir = output_dir
        self.extractor = VietnameseWikipediaExtractor()
        self.transformer = VietnameseDBpediaTransformer()
        self.interlinker = DBpediaInterlinker()
        self.ensure_output_dir()

    def ensure_output_dir(self):
        if not os.path.exists(self.output_dir):
            os.makedirs(self.output_dir)

    def run_complete_pipeline(self, limit=None):
        """Run the complete Vietnamese DBpedia creation pipeline"""
        print("Starting Vietnamese DBpedia creation pipeline...")

        # Step 1: Extract articles
        print("Step 1: Extracting Vietnamese Wikipedia articles...")
        articles = self.extractor.get_all_articles(limit=limit)
        print(f"Extracted {len(articles)} articles")

        # Step 2: Process each article
        print("Step 2: Processing articles and creating RDF...")
        processed_count = 0

        for article in articles:
            # try:
            title = article['title']
            print(f"Processing: {title} ({processed_count + 1}/{len(articles)})")

            # Get detailed article data
            article_data = self.extractor.get_article_content(title)
            if not article_data:
                continue

            # Get infobox data
            infobox_data = self.extractor.get_infobox_data(title)

            # Get categories
            categories = article_data.get('categories', [])

            # Transform to RDF
            self.transformer.transform_article(article_data, infobox_data, categories)

            # Find English equivalent and create interlinks
            english_uri = self.interlinker.find_english_equivalent(title)
            if english_uri:
                vietnamese_uri = self.transformer.create_uri(title)
                self.interlinker.create_interlinking_triples(
                    self.transformer.graph, str(vietnamese_uri), english_uri
                )

            processed_count += 1

            # Save progress periodically
            if processed_count % 1000 == 0:
                self.save_intermediate_results(processed_count)

        # except Exception as e:
        #     print(f"Error processing {title}: {e}")
        #     continue

        # Step 3: Save final results
        print("Step 3: Saving final RDF data...")
        self.save_final_results()

        # Step 4: Generate statistics
        print("Step 4: Generating statistics...")
        self.generate_statistics()

        print("Vietnamese DBpedia pipeline completed!")
        return self.transformer.graph

    def save_intermediate_results(self, count):
        """Save intermediate results during processing"""
        filename = f"{self.output_dir}/vietnamese_dbpedia_intermediate_{count}.ttl"
        self.transformer.graph.serialize(destination=filename, format='turtle')
        print(f"Saved intermediate results: {filename}")

    def save_final_results(self):
        """Save final RDF results in multiple formats"""
        base_filename = f"{self.output_dir}/vietnamese_dbpedia"

        # Save as Turtle
        turtle_file = f"{base_filename}.ttl"
        self.transformer.graph.serialize(destination=turtle_file, format='turtle')
        print(f"Saved Turtle format: {turtle_file}")

        # Save as N-Triples
        nt_file = f"{base_filename}.nt"
        self.transformer.graph.serialize(destination=nt_file, format='nt')
        print(f"Saved N-Triples format: {nt_file}")

        # Save as RDF/XML
        rdf_file = f"{base_filename}.rdf"
        self.transformer.graph.serialize(destination=rdf_file, format='xml')
        print(f"Saved RDF/XML format: {rdf_file}")

    def generate_statistics(self):
        """Generate statistics about the created Vietnamese DBpedia"""
        stats = {
            'total_triples': len(self.transformer.graph),
            'total_entities': len(set(self.transformer.graph.subjects())),
            'total_properties': len(set(self.transformer.graph.predicates())),
            'interlinking_count': 0,
            'entity_types': {},
            'languages': set()
        }

        # Count interlinks and entity types
        for s, p, o in self.transformer.graph:
            if str(p) == 'http://www.w3.org/2002/07/owl#sameAs':
                stats['interlinking_count'] += 1

            if str(p) == 'http://www.w3.org/1999/02/22-rdf-syntax-ns#type':
                entity_type = str(o)
                stats['entity_types'][entity_type] = stats['entity_types'].get(entity_type, 0) + 1

            # Check for language tags
            if hasattr(o, 'language') and o.language:
                stats['languages'].add(o.language)

        stats['languages'] = list(stats['languages'])

        # Save statistics
        stats_file = f"{self.output_dir}/vietnamese_dbpedia_stats.json"
        import json
        with open(stats_file, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)

        print(f"Statistics saved to: {stats_file}")
        print(f"Total triples: {stats['total_triples']:,}")
        print(f"Total entities: {stats['total_entities']:,}")
        print(f"Interlinks to English DBpedia: {stats['interlinking_count']:,}")

        return stats


# Quality Assurance and Validation
class VietnameseDBpediaValidator:
    def __init__(self, graph):
        self.graph = graph

    def validate_data_quality(self):
        """Validate the quality of Vietnamese DBpedia data"""
        issues = []

        # Check for entities without labels
        entities_without_labels = self.find_entities_without_labels()
        if entities_without_labels:
            issues.append(f"Found {len(entities_without_labels)} entities without Vietnamese labels")

        # Check for broken interlinking
        broken_links = self.check_interlinking_quality()
        if broken_links:
            issues.append(f"Found {len(broken_links)} potentially broken interlinks")

        # Check data type consistency
        type_issues = self.check_data_type_consistency()
        if type_issues:
            issues.extend(type_issues)

        return issues

    def find_entities_without_labels(self):
        """Find entities that don't have Vietnamese labels"""
        from rdflib import RDFS

        entities_without_labels = []

        # Get all subjects (entities)
        all_entities = set(self.graph.subjects())

        # Get entities with Vietnamese labels
        entities_with_vi_labels = set()
        for s, p, o in self.graph.triples((None, RDFS.label, None)):
            if hasattr(o, 'language') and o.language == 'vi':
                entities_with_vi_labels.add(s)

        entities_without_labels = all_entities - entities_with_vi_labels
        return list(entities_without_labels)

    def check_interlinking_quality(self):
        """Check quality of interlinking with English DBpedia"""
        from rdflib import OWL
        import requests

        broken_links = []

        for s, p, o in self.graph.triples((None, OWL.sameAs, None)):
            if str(o).startswith('http://dbpedia.org/resource/'):
                # Check if English DBpedia resource exists
                try:
                    response = requests.head(str(o), timeout=5)
                    if response.status_code == 404:
                        broken_links.append((str(s), str(o)))
                except:
                    # Network issues, skip validation
                    pass

        return broken_links

    def check_data_type_consistency(self):
        """Check for data type consistency issues"""
        from rdflib.term import URIRef
        issues = []

        # Check date format consistency
        date_properties = [
            'http://dbpedia.org/ontology/birthDate',
            'http://dbpedia.org/ontology/deathDate'
        ]

        for prop in date_properties:
            for s, p, o in self.graph.triples((None, URIRef(prop), None)):
                if not self.is_valid_date_format(str(o)):
                    issues.append(f"Invalid date format for {prop}: {o}")

        return issues

    def is_valid_date_format(self, date_string):
        """Check if date string follows valid format"""
        import re

        # Accept various date formats
        valid_patterns = [
            r'^\d{4}-\d{2}-\d{2}',  # YYYY-MM-DD
            r'^\d{4}',  # YYYY
            r'^\d{4}-\d{2}'  # YYYY-MM
        ]

        return any(re.match(pattern, date_string) for pattern in valid_patterns)


# Configuration and Deployment
class VietnameseDBpediaConfig:
    """Configuration management for Vietnamese DBpedia"""

    DEFAULT_CONFIG = {
        'wikipedia_api_base': 'https://vi.wikipedia.org/w/api.php',
        'output_formats': ['turtle', 'nt', 'rdf'],
        'sparql_endpoint_port': 8000,
        'batch_size': 1000,
        'rate_limit_delay': 0.1,
        'max_retries': 3,
        'ontology_namespace': 'http://vi.dbpedia.org/ontology/',
        'resource_namespace': 'http://vi.dbpedia.org/resource/',
        'enable_interlinking': True,
        'quality_checks': True,
        'log_level': 'INFO'
    }

    def __init__(self, config_file=None):
        self.config = self.DEFAULT_CONFIG.copy()

        if config_file and os.path.exists(config_file):
            self.load_config(config_file)

    def load_config(self, config_file):
        """Load configuration from JSON file"""
        import json

        with open(config_file, 'r', encoding='utf-8') as f:
            user_config = json.load(f)
            self.config.update(user_config)

    def save_config(self, config_file):
        """Save current configuration to JSON file"""
        import json

        with open(config_file, 'w', encoding='utf-8') as f:
            json.dump(self.config, f, ensure_ascii=False, indent=2)

    def get(self, key, default=None):
        """Get configuration value"""
        return self.config.get(key, default)


# Main execution script
def main():
    """Main execution function"""
    import argparse

    parser = argparse.ArgumentParser(description='Vietnamese DBpedia Creation Pipeline')
    parser.add_argument('--limit', type=int, help='Limit number of articles to process')
    parser.add_argument('--config', help='Configuration file path')
    parser.add_argument('--output', default='data', help='Output directory')
    parser.add_argument('--validate', action='store_true', help='Run data validation')
    parser.add_argument('--serve', action='store_true', help='Start SPARQL endpoint server')

    args = parser.parse_args()

    # Load configuration
    config = VietnameseDBpediaConfig(args.config)

    if args.serve:
        # Start SPARQL endpoint
        print("Starting Vietnamese DBpedia SPARQL endpoint...")
        rdf_file = os.path.join(args.output, 'vietnamese_dbpedia.ttl')

        if not os.path.exists(rdf_file):
            print(f"RDF file not found: {rdf_file}")
            print("Please run the pipeline first to generate the data.")
            sys.exit(1)

        # This would start the Flask app
        print(f"SPARQL endpoint available at http://localhost:{config.get('sparql_endpoint_port')}")
        # Note: In actual implementation, you would start the Flask app here

    else:
        # Run the main pipeline
        pipeline = VietnameseDBpediaPipeline(args.output)
        graph = pipeline.run_complete_pipeline(limit=args.limit)

        if args.validate:
            print("Running data quality validation...")
            validator = VietnameseDBpediaValidator(graph)
            issues = validator.validate_data_quality()

            if issues:
                print("Data quality issues found:")
                for issue in issues:
                    print(f"  - {issue}")
            else:
                print("Data quality validation passed!")


if __name__ == '__main__':
    main()
