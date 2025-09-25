# gradio_endpoint.py
import gradio as gr
import pandas as pd
import json
import logging
from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery
from rdflib.namespace import RDF, RDFS, OWL
import os
from datetime import datetime

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class VietnameseDBpediaGradioEndpoint:
    def __init__(self, graph_file_path):
        self.graph_file_path = graph_file_path
        self.graph = None
        self.stats = {}
        self.load_graph()
        self.setup_example_queries()

    def load_graph(self):
        """Load RDF graph from file"""
        try:
            if not os.path.exists(self.graph_file_path):
                raise FileNotFoundError(f"Graph file not found: {self.graph_file_path}")

            logger.info(f"Loading RDF graph from {self.graph_file_path}...")
            self.graph = Graph()

            # Determine format from file extension
            if self.graph_file_path.endswith('.ttl'):
                format_type = 'turtle'
            elif self.graph_file_path.endswith('.nt'):
                format_type = 'nt'
            elif self.graph_file_path.endswith('.rdf'):
                format_type = 'xml'
            else:
                format_type = 'turtle'  # default

            self.graph.parse(self.graph_file_path, format=format_type)

            # Generate basic stats
            self.generate_basic_stats()

            logger.info(f"Graph loaded successfully: {len(self.graph)} triples")

        except Exception as e:
            logger.error(f"Failed to load graph: {e}")
            # Create empty graph as fallback
            self.graph = Graph()
            self.stats = {"error": str(e)}

    def generate_basic_stats(self):
        """Generate basic statistics about the graph"""
        try:
            self.stats = {
                'total_triples': len(self.graph),
                'total_subjects': len(set(self.graph.subjects())),
                'total_predicates': len(set(self.graph.predicates())),
                'total_objects': len(set(self.graph.objects())),
                'last_loaded': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }

            # Count entity types
            entity_types = {}
            for s, p, o in self.graph.triples((None, RDF.type, None)):
                entity_type = str(o)
                entity_types[entity_type] = entity_types.get(entity_type, 0) + 1

            self.stats['entity_types'] = dict(sorted(entity_types.items(), key=lambda x: x[1], reverse=True)[:10])

            # Count interlinks
            interlink_count = 0
            for s, p, o in self.graph.triples((None, OWL.sameAs, None)):
                if str(o).startswith('http://dbpedia.org/resource/'):
                    interlink_count += 1

            self.stats['interlinks_to_english'] = interlink_count

        except Exception as e:
            logger.error(f"Error generating stats: {e}")
            self.stats['error'] = str(e)

    def setup_example_queries(self):
        """Setup example SPARQL queries"""
        self.example_queries = {
            "Liệt kê 10 thực thể đầu tiên": """
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?subject ?label WHERE {
    ?subject rdfs:label ?label .
    FILTER(lang(?label) = 'vi')
}
LIMIT 10
""",

            "Tìm các tỉnh thành Việt Nam": """
PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

SELECT ?province ?label WHERE {
    ?province rdf:type vdbpo:VietnameseProvince .
    ?province rdfs:label ?label .
    FILTER(lang(?label) = 'vi')
}
ORDER BY ?label
""",

            "Tìm nhân vật lịch sử có ngày sinh": """
PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>
PREFIX dbpo: <http://dbpedia.org/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?person ?name ?birthDate WHERE {
    ?person rdf:type vdbpo:VietnameseHistoricalPerson .
    ?person rdfs:label ?name .
    ?person dbpo:birthDate ?birthDate .
    FILTER(lang(?name) = 'vi')
}
ORDER BY ?birthDate
LIMIT 20
""",

            "Liên kết với English DBpedia": """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?vietnamese ?vietnameseLabel ?english WHERE {
    ?vietnamese owl:sameAs ?english .
    ?vietnamese rdfs:label ?vietnameseLabel .
    FILTER(STRSTARTS(STR(?english), "http://dbpedia.org/resource/"))
    FILTER(lang(?vietnameseLabel) = 'vi')
}
LIMIT 20
""",

            "Thống kê các loại thực thể": """
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

SELECT ?type (COUNT(?entity) as ?count) WHERE {
    ?entity rdf:type ?type .
    FILTER(STRSTARTS(STR(?type), "http://vi.dbpedia.org/ontology/"))
}
GROUP BY ?type
ORDER BY DESC(?count)
""",

            "Tìm món ăn Việt Nam": """
PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?dish ?name ?description WHERE {
    ?dish rdf:type vdbpo:VietnameseCuisine .
    ?dish rdfs:label ?name .
    OPTIONAL { ?dish rdfs:comment ?description }
    FILTER(lang(?name) = 'vi')
}
ORDER BY ?name
""",

            "Tìm địa điểm có tọa độ": """
PREFIX geo: <http://www.w3.org/2003/01/geo/wgs84_pos#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?place ?name ?lat ?long WHERE {
    ?place geo:lat ?lat .
    ?place geo:long ?long .
    ?place rdfs:label ?name .
    FILTER(lang(?name) = 'vi')
}
LIMIT 15
"""
        }

    def execute_sparql_query(self, query, output_format="table"):
        """Execute SPARQL query and return results"""
        if not query or not query.strip():
            return "Vui lòng nhập truy vấn SPARQL", None, "Lỗi: Truy vấn trống"

        try:
            logger.info(f"Executing SPARQL query: {query[:100]}...")

            # Execute query
            results = self.graph.query(query)

            # Convert results based on format
            if output_format == "table":
                return self.format_results_as_dataframe(results, query)
            elif output_format == "json":
                return self.format_results_as_json(results), None, "Thành công"
            elif output_format == "csv":
                df, _, status = self.format_results_as_dataframe(results, query)
                if isinstance(df, pd.DataFrame):
                    csv_string = df.to_csv(index=False)
                    return csv_string, None, status
                else:
                    return df, None, status  # Error message
            else:
                return "Định dạng không được hỗ trợ", None, "Lỗi"

        except Exception as e:
            error_msg = f"Lỗi thực hiện truy vấn: {str(e)}"
            logger.error(error_msg)
            return error_msg, None, "Lỗi"

    def format_results_as_dataframe(self, results, query):
        """Format SPARQL results as pandas DataFrame"""
        try:
            if not results:
                return "Không có kết quả", None, "Không có dữ liệu"

            # Get variable names
            if hasattr(results, 'vars') and results.vars:
                var_names = [str(var) for var in results.vars]
            else:
                # Try to extract variables from query
                import re
                var_pattern = r'SELECT\s+(.*?)\s+WHERE'
                match = re.search(var_pattern, query.upper(), re.DOTALL)
                if match:
                    select_clause = match.group(1)
                    var_names = re.findall(r'\?(\w+)', select_clause)
                else:
                    var_names = ['subject', 'predicate', 'object']  # default

            # Convert results to list of dictionaries
            rows = []
            for row in results:
                row_dict = {}
                for i, var in enumerate(var_names):
                    if i < len(row) and row[i] is not None:
                        value = str(row[i])
                        # Truncate very long URLs for better display
                        if len(value) > 100:
                            value = value[:97] + "..."
                        row_dict[var] = value
                    else:
                        row_dict[var] = ""
                rows.append(row_dict)

            if not rows:
                return "Không có kết quả", None, "Không có dữ liệu"

            # Create DataFrame
            df = pd.DataFrame(rows)

            status = f"Tìm thấy {len(rows)} kết quả"
            return df, None, status

        except Exception as e:
            error_msg = f"Lỗi xử lý kết quả: {str(e)}"
            return error_msg, None, "Lỗi"

    def format_results_as_json(self, results):
        """Format SPARQL results as JSON"""
        try:
            formatted_results = {
                "head": {"vars": []},
                "results": {"bindings": []}
            }

            if hasattr(results, 'vars'):
                formatted_results["head"]["vars"] = [str(var) for var in results.vars]

            for row in results:
                binding = {}
                if hasattr(results, 'vars'):
                    for i, var in enumerate(results.vars):
                        if i < len(row) and row[i] is not None:
                            binding[str(var)] = {
                                "type": "uri" if str(row[i]).startswith('http') else "literal",
                                "value": str(row[i])
                            }
                formatted_results["results"]["bindings"].append(binding)

            return json.dumps(formatted_results, ensure_ascii=False, indent=2)

        except Exception as e:
            return f"Lỗi tạo JSON: {str(e)}"

    def get_stats_display(self):
        """Get formatted statistics for display"""
        if 'error' in self.stats:
            return f"⚠️ Lỗi tải dữ liệu: {self.stats['error']}"

        stats_text = f"""
📊 **Thống kê Vietnamese DBpedia**

🔹 **Tổng số triples**: {self.stats.get('total_triples', 0):,}
🔹 **Tổng số thực thể**: {self.stats.get('total_subjects', 0):,}  
🔹 **Tổng số thuộc tính**: {self.stats.get('total_predicates', 0):,}
🔹 **Liên kết với English DBpedia**: {self.stats.get('interlinks_to_english', 0):,}
🔹 **Thời gian tải**: {self.stats.get('last_loaded', 'Chưa rõ')}

**Top 5 loại thực thể:**
"""

        entity_types = self.stats.get('entity_types', {})
        for entity_type, count in list(entity_types.items())[:5]:
            # Simplify the URI for display
            simple_name = entity_type.split('/')[-1] if '/' in entity_type else entity_type
            stats_text += f"• {simple_name}: {count:,}\n"

        return stats_text

    def load_example_query(self, example_name):
        """Load an example query"""
        return self.example_queries.get(example_name, "")


# Create the Gradio interface
def create_gradio_interface(graph_file_path):
    """Create and configure the Gradio interface"""

    # Initialize the endpoint
    endpoint = VietnameseDBpediaGradioEndpoint(graph_file_path)

    # Custom CSS for better styling
    css = """
    .gradio-container {
        font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    }

    .query-box textarea {
        font-family: 'Courier New', monospace;
        font-size: 14px;
    }

    .stats-box {
        background-color: #f8f9fa;
        padding: 15px;
        border-radius: 8px;
        border: 1px solid #dee2e6;
    }

    .example-button {
        margin: 2px;
    }
    """

    # Create the interface
    with gr.Blocks(css=css, title="Vietnamese DBpedia SPARQL Endpoint", theme=gr.themes.Soft()) as interface:

        # Header
        gr.Markdown("""
        # 🇻🇳 Vietnamese DBpedia SPARQL Endpoint

        Truy vấn dữ liệu từ Vietnamese DBpedia sử dụng SPARQL. 
        Vietnamese DBpedia chứa thông tin có cấu trúc được trích xuất từ Wikipedia tiếng Việt.
        """)

        # Statistics section
        with gr.Row():
            stats_display = gr.Markdown(
                value=endpoint.get_stats_display(),
                elem_classes=["stats-box"]
            )

        # Main query interface
        with gr.Row():
            with gr.Column(scale=2):
                # Query input
                query_input = gr.Textbox(
                    label="Truy vấn SPARQL",
                    placeholder="Nhập truy vấn SPARQL của bạn ở đây...",
                    lines=10,
                    elem_classes=["query-box"],
                    value=endpoint.example_queries["Liệt kê 10 thực thể đầu tiên"]
                )

                # Control buttons
                with gr.Row():
                    execute_btn = gr.Button("🔍 Thực hiện truy vấn", variant="primary")
                    clear_btn = gr.Button("🗑️ Xóa", variant="secondary")

                # Format selection
                output_format = gr.Radio(
                    choices=["table", "json", "csv"],
                    value="table",
                    label="Định dạng kết quả"
                )

            with gr.Column(scale=1):
                # Example queries
                gr.Markdown("### 📋 Ví dụ truy vấn:")

                example_buttons = []
                for example_name in endpoint.example_queries.keys():
                    btn = gr.Button(
                        example_name,
                        elem_classes=["example-button"],
                        size="sm"
                    )
                    example_buttons.append((btn, example_name))

        # Results section
        gr.Markdown("### 📊 Kết quả:")

        with gr.Row():
            result_status = gr.Textbox(
                label="Trạng thái",
                interactive=False,
                max_lines=1
            )

        # Results display (will be updated based on format)
        result_dataframe = gr.Dataframe(
            label="Kết quả dạng bảng",
            visible=True,
            wrap=True
        )

        result_text = gr.Textbox(
            label="Kết quả dạng text",
            lines=15,
            visible=False,
            interactive=False
        )

        # Event handlers
        def execute_query_handler(query, format_type):
            result, _, status = endpoint.execute_sparql_query(query, format_type)

            if format_type == "table":
                if isinstance(result, pd.DataFrame):
                    return result, "", status, gr.update(visible=True), gr.update(visible=False)
                else:
                    return None, result, status, gr.update(visible=False), gr.update(visible=True)
            else:
                return None, result, status, gr.update(visible=False), gr.update(visible=True)

        def clear_query():
            return "", None, "", "Đã xóa truy vấn"

        def load_example(example_name):
            return endpoint.load_example_query(example_name)

        # Format change handler
        def on_format_change(format_type):
            if format_type == "table":
                return gr.update(visible=True), gr.update(visible=False)
            else:
                return gr.update(visible=False), gr.update(visible=True)

        # Bind events
        execute_btn.click(
            execute_query_handler,
            inputs=[query_input, output_format],
            outputs=[result_dataframe, result_text, result_status, result_dataframe, result_text]
        )

        clear_btn.click(
            clear_query,
            outputs=[query_input, result_dataframe, result_text, result_status]
        )

        # Bind example buttons
        for btn, example_name in example_buttons:
            btn.click(
                lambda name=example_name: load_example(name),
                outputs=[query_input]
            )

        # Format change handler
        output_format.change(
            on_format_change,
            inputs=[output_format],
            outputs=[result_dataframe, result_text]
        )

        # Footer
        gr.Markdown("""
        ---

        ### 🔗 Namespaces hữu ích:

        ```
        PREFIX vdbp: <http://vi.dbpedia.org/resource/>
        PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>
        PREFIX dbpo: <http://dbpedia.org/ontology/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX geo: <http://www.w3.org/2003/01/geo/wgs84_pos#>
        ```

        ### 💡 Mẹo:
        - Sử dụng `LIMIT` để giới hạn số kết quả
        - Sử dụng `FILTER(lang(?label) = 'vi')` để lọc nhãn tiếng Việt
        - Sử dụng `ORDER BY` để sắp xếp kết quả
        - Các ví dụ bên phải sẽ giúp bạn bắt đầu
        """)

    return interface


# Main function to run the Gradio app
def main():
    import argparse

    parser = argparse.ArgumentParser(description='Vietnamese DBpedia Gradio SPARQL Endpoint')
    parser.add_argument('--graph-file',
                        default='ontology/vietnam_university_dbpedia.ttl',
                        help='Path to RDF graph file')
    parser.add_argument('--port', type=int, default=7860, help='Port to run on')
    parser.add_argument('--host', default='127.0.0.1', help='Host to bind to')
    parser.add_argument('--share', action='store_true', help='Create public link')
    parser.add_argument('--debug', action='store_true', help='Enable debug mode')

    args = parser.parse_args()

    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    # Create and launch the interface
    try:
        print(f"🚀 Launching Vietnamese DBpedia SPARQL Endpoint...")
        print(f"📁 Graph file: {args.graph_file}")

        interface = create_gradio_interface(args.graph_file)

        interface.launch(
            server_name=args.host,
            server_port=args.port,
            share=args.share,
            show_error=True,
            show_api=False
        )

    except Exception as e:
        print(f"❌ Failed to launch interface: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()