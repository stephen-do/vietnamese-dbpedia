# extractor.py
import requests
import json
import time
from urllib.parse import quote
import logging

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class VietnameseWikipediaExtractor:
    def __init__(self):
        self.base_url = "https://vi.wikipedia.org/w/api.php"
        self.session = requests.Session()
        # Set user agent to avoid being blocked
        self.session.headers.update({
            'User-Agent': 'Vietnamese-DBpedia-Bot/1.0 (https://github.com/vietnamese-dbpedia; contact@example.com)'
        })
        self.max_retries = 3
        self.retry_delay = 2

    def _make_request(self, params, retry_count=0):
        """
        Make HTTP request with proper error handling and retries
        """
        try:
            logger.debug(f"Making request with params: {params}")
            response = self.session.get(self.base_url, params=params, timeout=30)

            # Check HTTP status
            if response.status_code == 429:  # Too Many Requests
                logger.warning("Rate limited. Waiting longer...")
                time.sleep(10)
                if retry_count < self.max_retries:
                    return self._make_request(params, retry_count + 1)
                else:
                    raise Exception("Max retries exceeded for rate limiting")

            response.raise_for_status()  # Raise exception for bad status codes

            # Check if response is empty
            if not response.text.strip():
                logger.error("Empty response received")
                if retry_count < self.max_retries:
                    time.sleep(self.retry_delay)
                    return self._make_request(params, retry_count + 1)
                else:
                    return None

            # Check if response is JSON
            try:
                data = response.json()

                # Check for API errors
                if 'error' in data:
                    logger.error(f"API error: {data['error']}")
                    return None

                # Check for warnings
                if 'warnings' in data:
                    logger.warning(f"API warnings: {data['warnings']}")

                return data

            except json.JSONDecodeError as e:
                logger.error(f"JSON decode error: {e}")
                logger.error(f"Response content: {response.text[:500]}...")

                if retry_count < self.max_retries:
                    logger.info(f"Retrying request (attempt {retry_count + 1}/{self.max_retries})")
                    time.sleep(self.retry_delay * (retry_count + 1))  # Exponential backoff
                    return self._make_request(params, retry_count + 1)
                else:
                    logger.error("Max retries exceeded")
                    return None

        except requests.exceptions.Timeout:
            logger.error("Request timeout")
            if retry_count < self.max_retries:
                time.sleep(self.retry_delay)
                return self._make_request(params, retry_count + 1)
            return None

        except requests.exceptions.ConnectionError:
            logger.error("Connection error")
            if retry_count < self.max_retries:
                time.sleep(self.retry_delay)
                return self._make_request(params, retry_count + 1)
            return None

        except requests.exceptions.RequestException as e:
            logger.error(f"Request exception: {e}")
            return None

    def get_all_articles(self, limit=None):
        """Extract all Vietnamese Wikipedia articles with proper error handling"""
        articles = []
        apcontinue = None
        count = 0
        consecutive_failures = 0
        max_consecutive_failures = 5

        logger.info("Starting to extract Vietnamese Wikipedia articles...")

        while True:
            params = {
                'action': 'query',
                'list': 'allpages',
                'aplimit': 500,  # Reduced from 500 to be more conservative
                'format': 'json',
                'apnamespace': 0,  # Main namespace only
                'apfilterredir': 'nonredirects'  # Skip redirects
            }

            if apcontinue:
                params['apcontinue'] = apcontinue

            # Make request with error handling
            data = self._make_request(params)

            if data is None:
                consecutive_failures += 1
                logger.error(f"Request failed (consecutive failures: {consecutive_failures})")

                if consecutive_failures >= max_consecutive_failures:
                    logger.error("Too many consecutive failures, stopping extraction")
                    break

                logger.info("Waiting before retry...")
                time.sleep(5)
                continue

            # Reset failure counter on successful request
            consecutive_failures = 0

            # Process response
            if 'query' in data and 'allpages' in data['query']:
                batch = data['query']['allpages']

                if not batch:  # Empty batch
                    logger.info("Received empty batch, stopping extraction")
                    break

                articles.extend(batch)
                count += len(batch)

                logger.info(f"Collected {count} articles... (batch size: {len(batch)})")

                # Check limit
                if limit and count >= limit:
                    logger.info(f"Reached limit of {limit} articles")
                    articles = articles[:limit]  # Trim to exact limit
                    break

                # Check for continuation
                if 'continue' in data and 'apcontinue' in data['continue']:
                    apcontinue = data['continue']['apcontinue']
                    logger.debug(f"Continuing with: {apcontinue}")
                else:
                    logger.info("No more pages to fetch")
                    break
            else:
                logger.error(f"Unexpected response structure: {data}")
                break

            # Rate limiting - be respectful to Wikipedia
            time.sleep(0.2)  # Increased delay

        logger.info(f"Extraction completed. Total articles: {len(articles)}")
        return articles

    def get_article_content(self, title):
        """Get full content and metadata for an article with error handling"""
        if not title or not title.strip():
            logger.warning("Empty title provided")
            return None

        params = {
            'action': 'query',
            'titles': title,
            'prop': 'extracts|info|categories|links|templates|coordinates',
            'format': 'json',
            'exintro': False,
            'explaintext': False,
            'inprop': 'url',
            'cllimit': 50,  # Limit categories
            'pllimit': 50  # Limit page links
        }

        data = self._make_request(params)

        if not data:
            logger.error(f"Failed to get content for article: {title}")
            return None

        try:
            pages = data.get('query', {}).get('pages', {})

            if not pages:
                logger.warning(f"No pages found for title: {title}")
                return None

            page_id = list(pages.keys())[0]

            if page_id == '-1':
                logger.warning(f"Article not found: {title}")
                return None

            page_data = pages[page_id]

            # Add some validation
            if 'title' not in page_data:
                page_data['title'] = title

            return page_data

        except Exception as e:
            logger.error(f"Error processing article content for {title}: {e}")
            return None

    def get_infobox_data(self, title):
        """Extract infobox data using wikitext parsing with error handling"""
        if not title or not title.strip():
            return None

        params = {
            'action': 'query',
            'titles': title,
            'prop': 'revisions',
            'rvprop': 'content',
            'format': 'json',
            'rvslots': 'main',
            'rvlimit': 1  # Only get latest revision
        }

        data = self._make_request(params)

        if not data:
            logger.debug(f"Failed to get infobox data for: {title}")
            return None

        try:
            pages = data.get('query', {}).get('pages', {})

            if not pages:
                return None

            page_id = list(pages.keys())[0]

            if page_id == '-1':
                return None

            page_data = pages[page_id]

            if ('revisions' not in page_data or
                    not page_data['revisions'] or
                    'slots' not in page_data['revisions'][0] or
                    'main' not in page_data['revisions'][0]['slots'] or
                    '*' not in page_data['revisions'][0]['slots']['main']):
                logger.debug(f"No wikitext content found for: {title}")
                return None

            wikitext = page_data['revisions'][0]['slots']['main']['*']
            return self.parse_infobox(wikitext)

        except Exception as e:
            logger.error(f"Error getting infobox data for {title}: {e}")
            return None

    def parse_infobox(self, wikitext):
        """Parse Vietnamese infobox templates with improved regex"""
        import re

        if not wikitext:
            return None

        try:
            # Common Vietnamese infobox patterns - more flexible
            infobox_patterns = [
                r'\{\{\s*[Tt]hông tin\s+([^}]+?)\}\}',
                r'\{\{\s*[Hh]ộp thông tin\s+([^}]+?)\}\}',
                r'\{\{\s*[Ii]nfobox\s+([^}]+?)\}\}',
                r'\{\{\s*[Tt]hông\s+tin\s+([^}]+?)\}\}'
            ]

            infobox_data = {}

            for pattern in infobox_patterns:
                matches = re.finditer(pattern, wikitext, re.DOTALL | re.IGNORECASE)
                for match in matches:
                    try:
                        infobox_content = match.group(1)

                        # Parse key-value pairs from infobox
                        lines = infobox_content.split('\n')

                        for line in lines:
                            line = line.strip()

                            # Skip empty lines and comments
                            if not line or line.startswith('<!--'):
                                continue

                            # Look for key = value pattern
                            if '=' in line and not line.startswith('|'):
                                continue

                            if line.startswith('|') and '=' in line:
                                try:
                                    # Remove the leading |
                                    line = line[1:].strip()

                                    # Split on first =
                                    key, value = line.split('=', 1)
                                    key = key.strip()
                                    value = value.strip()

                                    # Clean up the value (remove wiki markup)
                                    value = self.clean_wiki_markup(value)

                                    if key and value:
                                        infobox_data[key] = value

                                except ValueError:
                                    # Skip malformed lines
                                    continue
                                except Exception as e:
                                    logger.debug(f"Error parsing infobox line '{line}': {e}")
                                    continue

                    except Exception as e:
                        logger.debug(f"Error parsing infobox match: {e}")
                        continue

            return infobox_data if infobox_data else None

        except Exception as e:
            logger.error(f"Error parsing infobox: {e}")
            return None

    def clean_wiki_markup(self, text):
        """Clean wiki markup from text"""
        if not text:
            return ""

        import re

        try:
            # Remove common wiki markup
            # Remove comments
            text = re.sub(r'<!--.*?-->', '', text, flags=re.DOTALL)

            # Remove file/image links
            text = re.sub(r'\[\[[Ff]ile:.*?\]\]', '', text)
            text = re.sub(r'\[\[[Ii]mage:.*?\]\]', '', text)

            # Remove simple wiki links, keep the display text
            text = re.sub(r'\[\[([^|\]]+)\|([^\]]+)\]\]', r'\2', text)
            text = re.sub(r'\[\[([^\]]+)\]\]', r'\1', text)

            # Remove external links
            text = re.sub(r'\[http[^\]]+\]', '', text)

            # Remove template calls (simple ones)
            text = re.sub(r'\{\{[^}]+\}\}', '', text)

            # Remove HTML tags
            text = re.sub(r'<[^>]+>', '', text)

            # Remove extra whitespace
            text = re.sub(r'\s+', ' ', text).strip()

            return text

        except Exception as e:
            logger.debug(f"Error cleaning markup: {e}")
            return text

    def test_connection(self):
        """Test connection to Wikipedia API"""
        logger.info("Testing connection to Vietnamese Wikipedia...")

        params = {
            'action': 'query',
            'meta': 'siteinfo',
            'format': 'json'
        }

        data = self._make_request(params)

        if data and 'query' in data:
            site_info = data['query'].get('general', {})
            logger.info(f"Connected to: {site_info.get('sitename', 'Vietnamese Wikipedia')}")
            logger.info(f"Language: {site_info.get('lang', 'vi')}")
            logger.info(f"Articles: {site_info.get('articles', 'unknown')}")
            return True
        else:
            logger.error("Failed to connect to Vietnamese Wikipedia")
            return False


# Test script
if __name__ == "__main__":
    import sys

    # Enable debug logging for testing
    logging.getLogger().setLevel(logging.DEBUG)

    extractor = VietnameseWikipediaExtractor()

    # Test connection first
    if not extractor.test_connection():
        print("Connection test failed!")
        sys.exit(1)

    print("Connection test passed!")

    # Test extracting a small number of articles
    print("Testing article extraction...")
    articles = extractor.get_all_articles(limit=5)

    if articles:
        print(f"Successfully extracted {len(articles)} articles:")
        for i, article in enumerate(articles[:3], 1):
            print(f"  {i}. {article.get('title', 'No title')}")

        # Test getting content for first article
        if articles:
            first_title = articles[0]['title']
            print(f"\nTesting content extraction for: {first_title}")

            content = extractor.get_article_content(first_title)
            if content:
                print(f"  Content keys: {list(content.keys())}")

            infobox = extractor.get_infobox_data(first_title)
            if infobox:
                print(f"  Infobox fields: {list(infobox.keys())}")
            else:
                print("  No infobox found")
    else:
        print("Failed to extract articles")
        sys.exit(1)

    print("All tests passed!")