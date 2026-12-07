import random
import requests
import json
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from markitdown import MarkItDown

TAG = __name__
logger = setup_logging()

CHANNEL_MAP = {
    "V2EX": "v2ex-share",
    "Zhihu": "zhihu",
    "Weibo": "weibo",
    "Lianhe Zaobao": "zaobao",
    "CoolApk": "coolapk",
    "MKTNews": "mktnews-flash",
    "WallstreetCN": "wallstreetcn-quick",
    "36Kr": "36kr-quick",
    "Douyin": "douyin",
    "Hupu": "hupu",
    "Baidu Tieba": "tieba",
    "Toutiao": "toutiao",
    "ITHome": "ithome",
    "The Paper": "thepaper",
    "Sputnik News": "sputniknewscn",
    "Reference News": "cankaoxiaoxi",
    "PCBeta": "pcbeta-windows11",
    "CLS": "cls-depth",
    "Xueqiu": "xueqiu-hotstock",
    "Gelonghui": "gelonghui",
    "FastBull": "fastbull-express",
    "Solidot": "solidot",
    "Hacker News": "hackernews",
    "Product Hunt": "producthunt",
    "Github": "github-trending-today",
    "Bilibili": "bilibili-hot-search",
    "Kuaishou": "kuaishou",
    "Kaopu News": "kaopu",
    "Jin10": "jin10",
    "Baidu Hot Search": "baidu",
    "Nowcoder": "nowcoder",
    "SSPai": "sspai",
    "Juejin": "juejin",
    "iFeng": "ifeng",
    "Chongbuluo": "chongbuluo-latest",
}


# Default news sources used when not specified in config
DEFAULT_NEWS_SOURCES = "The Paper;Baidu Hot Search;CLS"


def get_news_sources_from_config(conn):
    """Get news sources string from configuration."""
    try:
        # Try getting news sources from plugin config
        if (
            conn.config.get("plugins")
            and conn.config["plugins"].get("get_news_from_newsnow")
            and conn.config["plugins"]["get_news_from_newsnow"].get("news_sources")
        ):
            # Get configured news sources string
            news_sources_config = conn.config["plugins"]["get_news_from_newsnow"][
                "news_sources"
            ]

            if isinstance(news_sources_config, str) and news_sources_config.strip():
                logger.bind(tag=TAG).debug(f"Using configured news sources: {news_sources_config}")
                return news_sources_config
            else:
                logger.bind(tag=TAG).warning("News sources config is empty or malformed; using default config")
        else:
            logger.bind(tag=TAG).debug("News sources config not found; using default config")

        return DEFAULT_NEWS_SOURCES

    except Exception as e:
        logger.bind(tag=TAG).error(f"Failed to get news sources config: {e}, using default config")
        return DEFAULT_NEWS_SOURCES


# Get all available news source names from CHANNEL_MAP
available_sources = list(CHANNEL_MAP.keys())
example_sources_str = ", ".join(available_sources)

GET_NEWS_FROM_NEWSNOW_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "get_news_from_newsnow",
        "description": (
            "Fetch the latest news and randomly pick one item to report. "
            f"Users can choose from different news sources; standard names are: {example_sources_str}. "
            "For example, if the user asks for Baidu news, use Baidu Hot Search. Defaults to The Paper if omitted. "
            "Users can also ask for full details of the previous news item."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "description": f"Standard news source name, e.g. {example_sources_str}. Optional; uses default source if omitted",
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


def fetch_news_from_api(conn, source="thepaper"):
    """Fetch news list from API."""
    try:
        api_url = f"https://newsnow.busiyi.world/api/s?id={source}"

        news_config = conn.config.get("plugins", {}).get("get_news_from_newsnow", {})
        if news_config.get("url"):
            api_url = news_config["url"] + source

        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(api_url, headers=headers, timeout=10)
        response.raise_for_status()

        data = response.json()

        if "items" in data:
            return data["items"]
        else:
            logger.bind(tag=TAG).error(f"Invalid news API response format: {data}")
            return []

    except Exception as e:
        logger.bind(tag=TAG).error(f"Failed to fetch news from API: {e}")
        return []


def fetch_news_detail(url):
    """Fetch news detail page content and clean HTML using MarkItDown."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        # Clean HTML content using MarkItDown
        md = MarkItDown(enable_plugins=False)
        result = md.convert(response)

        # Get cleaned text content
        clean_text = result.text_content

        # Return notice if cleaned content is empty
        if not clean_text or len(clean_text.strip()) == 0:
            logger.bind(tag=TAG).warning(f"Cleaned news content is empty: {url}")
            return "Unable to parse news detail content; the site structure may be unsupported or restricted."

        return clean_text
    except Exception as e:
        logger.bind(tag=TAG).error(f"Failed to fetch news detail: {e}")
        return "Unable to fetch detailed content"


@register_function(
    "get_news_from_newsnow",
    GET_NEWS_FROM_NEWSNOW_FUNCTION_DESC,
    ToolType.SYSTEM_CTL,
)
def get_news_from_newsnow(
    conn, source: str = "The Paper", detail: bool = False, lang: str = "zh_CN"
):
    """Fetch news and randomly select one item to report, or fetch details of the previous news item."""
    try:
        # Get currently configured news sources
        news_sources = get_news_sources_from_config(conn)

        # If detail is True, fetch details of the previous news item
        detail = str(detail).lower() == "true"
        if detail:
            if (
                not hasattr(conn, "last_newsnow_link")
                or not conn.last_newsnow_link
                or "url" not in conn.last_newsnow_link
            ):
                return ActionResponse(
                    Action.REQLLM,
                    "Sorry, no recently queried news was found. Please fetch a news item first.",
                    None,
                )

            url = conn.last_newsnow_link.get("url")
            title = conn.last_newsnow_link.get("title", "Unknown title")
            source_id = conn.last_newsnow_link.get("source_id", "thepaper")
            source_name = CHANNEL_MAP.get(source_id, "Unknown source")

            if not url or url == "#":
                return ActionResponse(
                    Action.REQLLM, "Sorry, this news item has no available link for details.", None
                )

            logger.bind(tag=TAG).debug(
                f"Fetching news detail: {title}, source: {source_name}, URL={url}"
            )

            # Fetch news details
            detail_content = fetch_news_detail(url)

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
                # f"News source: {source_name}\n"
                f"Details: {detail_content}\n\n"
                f"(Summarize the news content above, extract key information, and present it naturally and smoothly to the user "
                f"without mentioning that it is a summary, as if telling a complete news story.)"
            )

            return ActionResponse(Action.REQLLM, detail_report, None)

        # Otherwise, fetch news list and pick one randomly
        # Convert display name to API source ID
        english_source_id = None

        # Check if the input name is in configured news sources
        news_sources_list = [
            name.strip() for name in news_sources.split(";") if name.strip()
        ]
        if source in news_sources_list:
            # Look up corresponding API ID in CHANNEL_MAP
            english_source_id = CHANNEL_MAP.get(source)

        # Fallback to default source if no ID is found
        if not english_source_id:
            logger.bind(tag=TAG).warning(f"Invalid news source: {source}, using default source The Paper")
            english_source_id = "thepaper"
            source = "The Paper"

        logger.bind(tag=TAG).info(f"Fetching news: source={source}({english_source_id})")

        # Fetch news list
        news_items = fetch_news_from_api(conn, english_source_id)

        if not news_items:
            return ActionResponse(
                Action.REQLLM,
                f"Sorry, failed to fetch news from {source}. Please try again later or try another news source.",
                None,
            )

        # Pick a random news item
        selected_news = random.choice(news_items)

        # Save current news link on connection for follow-up detail queries
        if not hasattr(conn, "last_newsnow_link"):
            conn.last_newsnow_link = {}
        conn.last_newsnow_link = {
            "url": selected_news.get("url", "#"),
            "title": selected_news.get("title", "Unknown title"),
            "source_id": english_source_id,
        }

        # Build news report
        news_report = (
            f"Respond to the user's news request in {lang} based on the following data:\n\n"
            f"Title: {selected_news['title']}\n"
            # f"News source: {source}\n"
            f"(Present this news headline naturally and smoothly, "
            f"and let the user know they can ask for full details to hear the complete article.)"
        )

        return ActionResponse(Action.REQLLM, news_report, None)

    except Exception as e:
        logger.bind(tag=TAG).error(f"Error fetching news: {e}")
        return ActionResponse(
            Action.REQLLM, "Sorry, an error occurred while fetching news. Please try again later.", None
        )
