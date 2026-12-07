import random
import requests
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action

TAG = __name__
logger = setup_logging()

GET_NEWS_FROM_CHINANEWS_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_news_from_chinanews",
        "description": (
            "Fetch the latest news and randomly pick one item to report. "
            "Users can specify a category such as society, tech, or world news. "
            "If omitted, society news is used by default. "
            "Users can also ask for full details of the previous news item."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "News category, e.g., society, tech, world. Optional; uses default category if omitted",
                },
                "detail": {
                    "type": "boolean",
                    "description": "Whether to fetch full details, defaults to false. If true, fetches details for the previous news item",
                },
                "lang": {
                    "type": "string",
                    "description": "Language code for the user response, e.g., zh_CN/zh_HK/en_US/ja_JP, defaults to zh_CN",
                },
            },
            "required": ["lang"],
        },
    },
}


def fetch_news_from_rss(rss_url):
    """Fetch news list from an RSS feed."""
    try:
        response = requests.get(rss_url)
        response.raise_for_status()

        # Parse XML
        root = ET.fromstring(response.content)

        # Find all item elements (news entries)
        news_items = []
        for item in root.findall(".//item"):
            title = (
                item.find("title").text if item.find("title") is not None else "Untitled"
            )
            link = item.find("link").text if item.find("link") is not None else "#"
            description = (
                item.find("description").text
                if item.find("description") is not None
                else "No description"
            )
            pubDate = (
                item.find("pubDate").text
                if item.find("pubDate") is not None
                else "Unknown time"
            )

            news_items.append(
                {
                    "title": title,
                    "link": link,
                    "description": description,
                    "pubDate": pubDate,
                }
            )

        return news_items
    except Exception as e:
        logger.bind(tag=TAG).error(f"Failed to fetch RSS news: {e}")
        return []


def fetch_news_detail(url):
    """Fetch and extract content from a news detail page."""
    try:
        response = requests.get(url)
        response.raise_for_status()

        soup = BeautifulSoup(response.content, "html.parser")

        # Try extracting main body content (adjust selectors for actual site structure)
        content_div = soup.select_one(
            ".content_desc, .content, article, .article-content"
        )
        if content_div:
            paragraphs = content_div.find_all("p")
            content = "\n".join(
                [p.get_text().strip() for p in paragraphs if p.get_text().strip()]
            )
            return content
        else:
            # Fallback to all paragraphs if specific content container is not found
            paragraphs = soup.find_all("p")
            content = "\n".join(
                [p.get_text().strip() for p in paragraphs if p.get_text().strip()]
            )
            return content[:2000]  # Limit length
    except Exception as e:
        logger.bind(tag=TAG).error(f"Failed to fetch news detail: {e}")
        return "Unable to fetch detailed content"


def map_category(category_text):
    """Map user-provided category text to a config key."""
    if not category_text:
        return None

    # Category mapping dict (supports society, world, finance; see config for more)
    category_map = {
        # Society news
        "society": "society_rss_url",
        "society news": "society_rss_url",
        # World news
        "world": "world_rss_url",
        "world news": "world_rss_url",
        "international": "world_rss_url",
        "international news": "world_rss_url",
        # Finance news
        "finance": "finance_rss_url",
        "finance news": "finance_rss_url",
        "economy": "finance_rss_url",
    }

    # Normalize to lowercase and strip whitespace
    normalized_category = category_text.lower().strip()

    # Return mapped key, or original input if no match
    return category_map.get(normalized_category, category_text)


@register_function(
    "get_news_from_chinanews",
    GET_NEWS_FROM_CHINANEWS_FUNCTION_DESC,
    ToolType.SYSTEM_CTL,
)
def get_news_from_chinanews(
    conn, category: str = None, detail: bool = False, lang: str = "zh_CN"
):
    """Fetch news and randomly select one item to report, or fetch details of the previous news item."""
    try:
        # If detail is True, fetch details of the previous news item
        if detail:
            if (
                not hasattr(conn, "last_news_link")
                or not conn.last_news_link
                or "link" not in conn.last_news_link
            ):
                return ActionResponse(
                    Action.REQLLM,
                    "Sorry, no recently queried news was found. Please fetch a news item first.",
                    None,
                )

            link = conn.last_news_link.get("link")
            title = conn.last_news_link.get("title", "Unknown title")

            if link == "#":
                return ActionResponse(
                    Action.REQLLM, "Sorry, this news item has no available link for details.", None
                )

            logger.bind(tag=TAG).debug(f"Fetching news detail: {title}, URL={link}")

            # Fetch news details
            detail_content = fetch_news_detail(link)

            if not detail_content or detail_content == "Unable to fetch detailed content":
                return ActionResponse(
                    Action.REQLLM,
                    f"Sorry, unable to fetch details for '{title}'; the link may have expired or the site structure changed.",
                    None,
                )

            # Build detail report
            detail_report = (
                f"Respond to the user's news detail request in {lang} based on the following data:\n\n"
                f"Title: {title}\n"
                f"Details: {detail_content}\n\n"
                f"(Summarize the news content above, extract key information, and present it naturally and smoothly to the user "
                f"without mentioning that it is a summary, as if telling a complete news story.)"
            )

            return ActionResponse(Action.REQLLM, detail_report, None)

        # Otherwise, fetch news list and pick one randomly
        # Get RSS URL from config
        rss_config = conn.config.get("plugins", {}).get("get_news_from_chinanews", {})
        default_rss_url = rss_config.get(
            "default_rss_url", "https://www.chinanews.com.cn/rss/society.xml"
        )

        # Map user-provided category to config key
        mapped_category = map_category(category)

        # Look up URL for the provided category in config
        rss_url = default_rss_url
        if mapped_category and mapped_category in rss_config:
            rss_url = rss_config[mapped_category]

        logger.bind(tag=TAG).info(
            f"Fetching news: raw_category={category}, mapped_category={mapped_category}, URL={rss_url}"
        )

        # Fetch news list
        news_items = fetch_news_from_rss(rss_url)

        if not news_items:
            return ActionResponse(
                Action.REQLLM, "Sorry, failed to fetch news information. Please try again later.", None
            )

        # Pick a random news item
        selected_news = random.choice(news_items)

        # Save current news link on connection for follow-up detail queries
        if not hasattr(conn, "last_news_link"):
            conn.last_news_link = {}
        conn.last_news_link = {
            "link": selected_news.get("link", "#"),
            "title": selected_news.get("title", "Unknown title"),
        }

        # Build news report
        news_report = (
            f"Respond to the user's news request in {lang} based on the following data:\n\n"
            f"Title: {selected_news['title']}\n"
            f"Published: {selected_news['pubDate']}\n"
            f"Content: {selected_news['description']}\n"
            f"(Present this news item naturally and smoothly, summarizing if helpful, "
            f"without extra filler. "
            f"If the user wants more details, let them know they can ask for full details on this story.)"
        )

        return ActionResponse(Action.REQLLM, news_report, None)

    except Exception as e:
        logger.bind(tag=TAG).error(f"Error fetching news: {e}")
        return ActionResponse(
            Action.REQLLM, "Sorry, an error occurred while fetching news. Please try again later.", None
        )
