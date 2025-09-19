# linker.py
import requests
import json
import time
from difflib import SequenceMatcher
import logging
from urllib.parse import quote

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class DBpediaInterlinker:
    def __init__(self):
        self.dbpedia_lookup = "http://lookup.dbpedia.org/api/search"
        self.wikidata_api = "https://www.wikidata.org/w/api.php"

        # Create session with proper headers
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Vietnamese-DBpedia-Interlinker/1.0 (https://github.com/vietnamese-dbpedia; contact@example.com)',
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip, deflate'
        })

        self.max_retries = 3
        self.retry_delay = 1
        self.request_timeout = 10

    def _make_request(self, url, params, retry_count=0):
        """
        Make HTTP request with proper error handling and retries
        """
        try:
            logger.debug(f"Making request to {url} with params: {params}")

            response = self.session.get(
                url,
                params=params,
                timeout=self.request_timeout
            )

            # Check HTTP status
            if response.status_code == 429:  # Too Many Requests
                wait_time = min(10 * (retry_count + 1), 60)  # Max 60 seconds
                logger.warning(f"Rate limited. Waiting {wait_time} seconds...")
                time.sleep(wait_time)

                if retry_count < self.max_retries:
                    return self._make_request(url, params, retry_count + 1)
                else:
                    logger.error("Max retries exceeded for rate limiting")
                    return None

            # Check for other HTTP errors
            if response.status_code == 404:
                logger.debug(f"Resource not found (404) for URL: {url}")
                return None

            if response.status_code >= 400:
                logger.warning(f"HTTP error {response.status_code} for URL: {url}")
                if retry_count < self.max_retries:
                    time.sleep(self.retry_delay * (retry_count + 1))
                    return self._make_request(url, params, retry_count + 1)
                return None

            # Check if response is empty
            if not response.text.strip():
                logger.warning("Empty response received")
                if retry_count < self.max_retries:
                    time.sleep(self.retry_delay)
                    return self._make_request(url, params, retry_count + 1)
                return None

            # Try to parse JSON
            try:
                data = response.json()

                # Check for API-specific errors
                if isinstance(data, dict):
                    if 'error' in data:
                        logger.error(f"API error: {data['error']}")
                        return None
                    if 'warnings' in data:
                        logger.debug(f"API warnings: {data['warnings']}")

                return data

            except json.JSONDecodeError as e:
                logger.warning(f"JSON decode error: {e}")
                logger.debug(f"Response content (first 200 chars): {response.text[:200]}")

                if retry_count < self.max_retries:
                    logger.info(f"Retrying request (attempt {retry_count + 1}/{self.max_retries})")
                    time.sleep(self.retry_delay * (retry_count + 1))
                    return self._make_request(url, params, retry_count + 1)
                else:
                    logger.error("Max retries exceeded for JSON decode error")
                    return None

        except requests.exceptions.Timeout:
            logger.warning(f"Request timeout for URL: {url}")
            if retry_count < self.max_retries:
                time.sleep(self.retry_delay * (retry_count + 1))
                return self._make_request(url, params, retry_count + 1)
            return None

        except requests.exceptions.ConnectionError as e:
            logger.warning(f"Connection error for URL: {url} - {e}")
            if retry_count < self.max_retries:
                time.sleep(self.retry_delay * (retry_count + 1))
                return self._make_request(url, params, retry_count + 1)
            return None

        except requests.exceptions.RequestException as e:
            logger.error(f"Request exception for URL: {url} - {e}")
            return None

    def find_english_equivalent(self, vietnamese_title, article_type=None):
        """Find corresponding English DBpedia entity with error handling"""
        if not vietnamese_title or not vietnamese_title.strip():
            logger.warning("Empty Vietnamese title provided")
            return None

        try:
            logger.info(f"Finding English equivalent for: {vietnamese_title}")

            # Method 1: Use interlanguage links from Wikipedia
            interlang_link = self.get_interlanguage_link(vietnamese_title, 'en')
            if interlang_link:
                english_title = interlang_link.replace(' ', '_')
                english_uri = f"http://dbpedia.org/resource/{quote(english_title)}"
                logger.info(f"Found interlanguage link: {english_uri}")
                return english_uri

            # Method 2: Use Wikidata as intermediary
            logger.debug("Trying Wikidata lookup...")
            wikidata_id = self.get_wikidata_id(vietnamese_title)
            if wikidata_id:
                english_title = self.get_english_title_from_wikidata(wikidata_id)
                if english_title:
                    english_uri = f"http://dbpedia.org/resource/{quote(english_title.replace(' ', '_'))}"
                    logger.info(f"Found via Wikidata: {english_uri}")
                    return english_uri

            # Method 3: Direct lookup using DBpedia Lookup service
            logger.debug("Trying DBpedia Lookup service...")
            dbpedia_uri = self.lookup_dbpedia_entity(vietnamese_title, article_type)
            if dbpedia_uri:
                logger.info(f"Found via DBpedia Lookup: {dbpedia_uri}")
                return dbpedia_uri

            logger.info(f"No English equivalent found for: {vietnamese_title}")
            return None

        except Exception as e:
            logger.error(f"Error finding English equivalent for {vietnamese_title}: {e}")
            return None

    def get_interlanguage_link(self, title, target_lang='en'):
        """Get interlanguage link from Vietnamese Wikipedia with error handling"""
        if not title or not title.strip():
            return None

        url = "https://vi.wikipedia.org/w/api.php"
        params = {
            'action': 'query',
            'titles': title,
            'prop': 'langlinks',
            'lllang': target_lang,
            'format': 'json',
            'formatversion': 2  # Use newer API format
        }

        data = self._make_request(url, params)

        if not data:
            logger.debug(f"No response for interlanguage link: {title}")
            return None

        try:
            if 'query' not in data or 'pages' not in data['query']:
                logger.debug(f"Invalid response structure for interlanguage link: {title}")
                return None

            pages = data['query']['pages']

            if not pages or len(pages) == 0:
                logger.debug(f"No pages found for interlanguage link: {title}")
                return None

            page = pages[0]  # Using formatversion=2, so pages is a list

            if 'missing' in page:
                logger.debug(f"Page missing for interlanguage link: {title}")
                return None

            if 'langlinks' in page and page['langlinks']:
                for link in page['langlinks']:
                    if link['lang'] == target_lang:
                        logger.debug(f"Found interlanguage link: {link['title']}")
                        return link['title']

            logger.debug(f"No {target_lang} interlanguage link found for: {title}")
            return None

        except Exception as e:
            logger.error(f"Error processing interlanguage link for {title}: {e}")
            return None

    def get_wikidata_id(self, title):
        """Get Wikidata ID for Vietnamese Wikipedia article with error handling"""
        if not title or not title.strip():
            return None

        url = "https://vi.wikipedia.org/w/api.php"
        params = {
            'action': 'query',
            'titles': title,
            'prop': 'pageprops',
            'format': 'json',
            'formatversion': 2
        }

        data = self._make_request(url, params)

        if not data:
            return None

        try:
            if 'query' not in data or 'pages' not in data['query']:
                return None

            pages = data['query']['pages']

            if not pages or len(pages) == 0:
                return None

            page = pages[0]

            if 'missing' in page:
                return None

            if ('pageprops' in page and
                    page['pageprops'] and
                    'wikibase_item' in page['pageprops']):
                wikidata_id = page['pageprops']['wikibase_item']
                logger.debug(f"Found Wikidata ID {wikidata_id} for {title}")
                return wikidata_id

            return None

        except Exception as e:
            logger.error(f"Error getting Wikidata ID for {title}: {e}")
            return None

    def get_english_title_from_wikidata(self, wikidata_id):
        """Get English Wikipedia title from Wikidata ID with error handling"""
        if not wikidata_id:
            return None

        params = {
            'action': 'wbgetentities',
            'ids': wikidata_id,
            'props': 'sitelinks',
            'format': 'json',
            'formatversion': 2
        }

        data = self._make_request(self.wikidata_api, params)

        if not data:
            return None

        try:
            if ('entities' not in data or
                    wikidata_id not in data['entities']):
                return None

            entity = data['entities'][wikidata_id]

            if ('sitelinks' in entity and
                    'enwiki' in entity['sitelinks'] and
                    'title' in entity['sitelinks']['enwiki']):
                english_title = entity['sitelinks']['enwiki']['title']
                logger.debug(f"Found English title via Wikidata: {english_title}")
                return english_title

            return None

        except Exception as e:
            logger.error(f"Error getting English title from Wikidata {wikidata_id}: {e}")
            return None

    def lookup_dbpedia_entity(self, query, entity_type=None):
        """Lookup entity in DBpedia using text similarity with error handling"""
        if not query or not query.strip():
            return None

        params = {
            'query': query,
            'format': 'json',
            'maxResults': 10  # Increased for better matching
        }

        if entity_type:
            params['type'] = entity_type

        # DBpedia Lookup service can be unreliable, so we'll be more tolerant
        try:
            data = self._make_request(self.dbpedia_lookup, params)

            if not data:
                logger.debug(f"No response from DBpedia Lookup for: {query}")
                return None

            if not isinstance(data, dict) or 'results' not in data:
                logger.debug(f"Invalid response structure from DBpedia Lookup for: {query}")
                return None

            results = data['results']

            if not results or len(results) == 0:
                logger.debug(f"No results from DBpedia Lookup for: {query}")
                return None

            # Find best match based on label similarity
            best_match = None
            best_score = 0

            for result in results:
                if not isinstance(result, dict):
                    continue

                label = result.get('label', '').strip()
                uri = result.get('uri', '').strip()

                if not label or not uri:
                    continue

                # Calculate similarity score
                score = SequenceMatcher(None, query.lower(), label.lower()).ratio()

                if score > best_score:
                    best_score = score
                    best_match = uri

            if best_match and best_score > 0.6:  # Lower threshold for better recall
                logger.debug(f"Found DBpedia match with score {best_score:.2f}: {best_match}")
                return best_match
            else:
                logger.debug(f"No good DBpedia match found for: {query} (best score: {best_score:.2f})")
                return None

        except Exception as e:
            logger.warning(f"Error in DBpedia lookup for {query}: {e}")
            return None

    def create_interlinking_triples(self, graph, vietnamese_uri, english_uri):
        """Create interlinking triples between Vietnamese and English DBpedia"""
        if not vietnamese_uri or not english_uri:
            return

        try:
            from rdflib import URIRef
            from rdflib.namespace import OWL

            vietnamese_ref = URIRef(vietnamese_uri)
            english_ref = URIRef(english_uri)

            # Add owl:sameAs relationship
            graph.add((vietnamese_ref, OWL.sameAs, english_ref))
            logger.debug(f"Created interlink: {vietnamese_uri} owl:sameAs {english_uri}")

        except Exception as e:
            logger.error(f"Error creating interlinking triples: {e}")

    def test_services(self):
        """Test all external services"""
        logger.info("Testing external services...")

        # Test Vietnamese Wikipedia
        test_title = "Việt Nam"
        interlang = self.get_interlanguage_link(test_title, 'en')
        if interlang:
            logger.info(f"✓ Vietnamese Wikipedia API working (found: {interlang})")
        else:
            logger.warning("✗ Vietnamese Wikipedia API not working properly")

        # Test Wikidata
        wikidata_id = self.get_wikidata_id(test_title)
        if wikidata_id:
            logger.info(f"✓ Wikidata API working (found: {wikidata_id})")
        else:
            logger.warning("✗ Wikidata API not working properly")

        # Test DBpedia Lookup
        dbpedia_result = self.lookup_dbpedia_entity("Vietnam")
        if dbpedia_result:
            logger.info(f"✓ DBpedia Lookup working (found: {dbpedia_result})")
        else:
            logger.warning("✗ DBpedia Lookup not working properly")

        return True


# Safe wrapper for pipeline integration
class SafeDBpediaInterlinker(DBpediaInterlinker):
    """
    Safe wrapper that never raises exceptions, suitable for pipeline use
    """

    def find_english_equivalent_safe(self, vietnamese_title, article_type=None):
        """
        Safe version that returns None on any error instead of raising exception
        """
        try:
            return self.find_english_equivalent(vietnamese_title, article_type)
        except Exception as e:
            logger.error(f"Safe interlinker caught exception for {vietnamese_title}: {e}")
            return None

    def create_interlinking_triples_safe(self, graph, vietnamese_uri, english_uri):
        """
        Safe version that handles all errors gracefully
        """
        try:
            self.create_interlinking_triples(graph, vietnamese_uri, english_uri)
            return True
        except Exception as e:
            logger.error(f"Safe interlinker caught exception creating triples: {e}")
            return False


# Test script
if __name__ == "__main__":
    import sys

    # Enable debug logging for testing
    logging.getLogger().setLevel(logging.DEBUG)

    linker = DBpediaInterlinker()

    # Test services
    print("Testing interlinking services...")
    linker.test_services()

    # Test with some sample Vietnamese titles
    test_titles = [
        "Việt Nam",
        "Hồ Chí Minh",
        "Hà Nội",
        "Phở",
        "Nguyễn Du"
    ]

    print(f"\nTesting interlinking for {len(test_titles)} titles...")

    for title in test_titles:
        print(f"\nTesting: {title}")
        english_uri = linker.find_english_equivalent(title)
        if english_uri:
            print(f"  ✓ Found: {english_uri}")
        else:
            print(f"  ✗ No English equivalent found")

        # Add small delay to be respectful
        time.sleep(0.5)

    print("\nInterlinking test completed!")