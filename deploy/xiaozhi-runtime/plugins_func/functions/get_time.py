from datetime import datetime
import cnlunar
from plugins_func.register import register_function, ToolType, ActionResponse, Action

get_lunar_function_desc = {
    "type": "function",
    "function": {
        "name": "get_lunar",
        "description": (
            "Get lunar calendar and Chinese almanac info for a specific date. "
            "Users can query specific items such as lunar date, Heavenly Stems and Earthly Branches, solar terms, zodiac, constellation, Bazi, or auspicious/inauspicious activities. "
            "If no query is specified, defaults to the stem-branch year and lunar date. "
            "For basic queries like today's lunar date, use the context information directly instead of calling this tool."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Date to query in YYYY-MM-DD format, e.g., 2024-01-01. Uses today's date if omitted",
                },
                "query": {
                    "type": "string",
                    "description": "Specific info to query, such as lunar date, stems/branches, festivals, solar terms, zodiac, constellation, Bazi, or auspicious/inauspicious activities",
                },
            },
            "required": [],
        },
    },
}


@register_function("get_lunar", get_lunar_function_desc, ToolType.WAIT)
def get_lunar(date=None, query=None):
    """
    Get lunar calendar and almanac details including stems/branches, solar terms, zodiac, constellation, Bazi, and auspicious/inauspicious activities.
    """
    from core.utils.cache.manager import cache_manager, CacheType

    # Use provided date if given; otherwise use current date
    if date:
        try:
            now = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            return ActionResponse(
                Action.REQLLM,
                "Invalid date format, please use YYYY-MM-DD format, e.g., 2024-01-01",
                None,
            )
    else:
        now = datetime.now()

    current_date = now.strftime("%Y-%m-%d")

    # Use default text if query is None
    if query is None:
        query = "default stem-branch year and lunar date"

    # Try fetching lunar info from cache
    lunar_cache_key = f"lunar_info_{current_date}"
    cached_lunar_info = cache_manager.get(CacheType.LUNAR, lunar_cache_key)
    if cached_lunar_info:
        return ActionResponse(Action.REQLLM, cached_lunar_info, None)

    response_text = f"Respond to the user's query based on the following info, focusing on {query}:\n"

    lunar = cnlunar.Lunar(now, godType="8char")
    response_text += (
        "Lunar info:\n"
        "%s %s %s\n" % (lunar.lunarYearCn, lunar.lunarMonthCn[:-1], lunar.lunarDayCn)
        + "Stems & Branches: %s(Y) %s(M) %s(D)\n" % (lunar.year8Char, lunar.month8Char, lunar.day8Char)
        + "Zodiac: %s\n" % (lunar.chineseYearZodiac)
        + "Bazi: %s\n"
        % (
            " ".join(
                [lunar.year8Char, lunar.month8Char, lunar.day8Char, lunar.twohour8Char]
            )
        )
        + "Today's festivals: %s\n"
        % (
            ",".join(
                filter(
                    None,
                    (
                        lunar.get_legalHolidays(),
                        lunar.get_otherHolidays(),
                        lunar.get_otherLunarHolidays(),
                    ),
                )
            )
        )
        + "Today's solar term: %s\n" % (lunar.todaySolarTerms)
        + "Next solar term: %s %s-%s-%s\n"
        % (
            lunar.nextSolarTerm,
            lunar.nextSolarTermYear,
            lunar.nextSolarTermDate[0],
            lunar.nextSolarTermDate[1],
        )
        + "This year's solar terms: %s\n"
        % (
            ", ".join(
                [
                    f"{term}({date[0]}/{date[1]})"
                    for term, date in lunar.thisYearSolarTermsDic.items()
                ]
            )
        )
        + "Zodiac clash: %s\n" % (lunar.chineseZodiacClash)
        + "Constellation: %s\n" % (lunar.starZodiac)
        + "Nayin: %s\n" % lunar.get_nayin()
        + "Pengzu taboos: %s\n" % (lunar.get_pengTaboo(delimit=", "))
        + "Day officer: %s\n" % lunar.get_today12DayOfficer()[0]
        + "Day spirit: %s(%s)\n"
        % (lunar.get_today12DayOfficer()[1], lunar.get_today12DayOfficer()[2])
        + "28 mansions: %s\n" % lunar.get_the28Stars()
        + "Lucky directions: %s\n" % " ".join(lunar.get_luckyGodsDirection())
        + "Fetal god: %s\n" % lunar.get_fetalGod()
        + "Auspicious: %s\n" % ", ".join(lunar.goodThing[:10])
        + "Inauspicious: %s\n" % ", ".join(lunar.badThing[:10])
        + "(Default to stem-branch year and lunar date; only include auspicious/inauspicious activities if explicitly requested.)"
    )

    # Cache lunar info
    cache_manager.set(CacheType.LUNAR, lunar_cache_key, response_text)

    return ActionResponse(Action.REQLLM, response_text, None)
