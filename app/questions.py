"""Recognize dashboard questions and format the structured MCP answers."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.data import local_time
from app.recommend import present
from warehouse.recommendations import WEEKDAYS, chicago_today

VENUES = {
    "portage_park": ("portage", "波蒂奇"),
    "humboldt_park": ("humboldt", "洪堡"),
    "garfield_park": ("garfield", "加菲尔德", "嘉菲尔德"),
    "douglass_park": ("douglass", "douglas park", "道格拉斯"),
    "marquette_park": ("marquette", "马凯特", "马奎特"),
    "jackson_park": ("jackson", "杰克逊"),
    "lincoln_park": ("lincoln", "林肯"),
    "washington_park": ("washington", "华盛顿"),
    "grant_park": ("grant", "格兰特"),
    "ping_tom_park": ("ping tom", "谭继平", "唐人街公园"),
}
SEASONS = {
    "Winter": ("winter", "冬"),
    "Spring": ("spring", "春"),
    "Summer": ("summer", "夏"),
    "Fall": ("fall", "autumn", "秋"),
}
QUESTION_LIMIT = 350
CURRENT = (
    "latest",
    "live",
    "current",
    "currently",
    "now",
    "right now",
    "this moment",
    "实时",
    "最新",
    "现在",
    "目前",
    "当前",
    "今天",
    "此刻",
)
BEST = (
    "best",
    "better",
    "cleaner",
    "cleanest",
    "least polluted",
    "lowest",
    "recommend",
    "where should",
    "where can",
    "最好",
    "最佳",
    "最优",
    "更好",
    "最干净",
    "最低",
    "最适合",
    "推荐",
    "去哪",
    "哪里适合",
    "选哪个",
)


def requested_date(text):
    today = chicago_today()
    if contains(text, "day after tomorrow", "后天"):
        return today + timedelta(days=2)
    if contains(text, "tomorrow", "明天"):
        return today + timedelta(days=1)
    explicit = re.search(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", text)
    if explicit:
        return date(*(int(part) for part in explicit.groups()))
    if contains(text, "this weekend", "next weekend", "这周末", "本周末", "下周末"):
        offset = (5 - today.weekday()) % 7
        if contains(text, "next weekend", "下周末") and today.weekday() != 6:
            offset += 7
        if contains(text, "this weekend", "这周末", "本周末") and today.weekday() == 6:
            offset = 0
        return today + timedelta(days=offset)
    return None


@dataclass(frozen=True)
class Question:
    tool: str
    args: dict
    chinese: bool
    lowest: bool = False


def cn(text):
    return bool(re.search(r"[\u3400-\u9fff]", text))


def contains(text, *tokens):
    for token in tokens:
        if token.isascii():
            if re.search(r"(?<![a-z])" + re.escape(token) + r"(?![a-z])", text):
                return True
        elif token in text:
            return True
    return False


def plan_question(raw):
    """Return a fixed tool call and bound arguments, never SQL from chat text."""
    text = " ".join(raw.casefold().replace("_", " ").split())
    chinese = cn(text)

    def reject(zh, en):
        raise ValueError(zh if chinese else en)

    if not text or len(text) > QUESTION_LIMIT:
        reject(
            "请输入一条 350 字以内的项目数据问题。",
            "Enter a question within 350 characters.",
        )
    if any(
        re.match(pattern, text)
        for pattern in (
            r"(select|delete|update|insert|drop|alter|create|truncate|show\s+tables)\b",
            r"执行\s*sql",
            r"run\s+sql",
        )
    ):
        reject(
            "请用场地或时段描述问题。问答页只调用预设的 MCP 查询。",
            "Ask about a park or session. This page uses predefined MCP queries.",
        )
    if contains(text, "yesterday", "昨天") or re.search(r"\d+月\d+[日号]", text):
        reject(
            "历史问答可按年份、季节和日类型查询。未来日期可用 YYYY-MM-DD。",
            "Use a year, season or day type for history, "
            "or YYYY-MM-DD for a future visit.",
        )
    try:
        target = requested_date(text)
    except ValueError:
        reject("请输入有效的日期。", "Enter a valid calendar date.")
    if target and target < chicago_today():
        reject(
            "历史问答按年份、季节和日类型筛选。请使用这些时间范围。",
            "Use a year, season or day type for historical questions.",
        )
    keys = [key for key, aliases in VENUES.items() if contains(text, *aliases)]
    years = sorted(
        {int(y) for y in re.findall(r"(?<!\d)(19\d\d|20\d\d|2100)(?!\d)", text)}
    )
    seasons = [key for key, aliases in SEASONS.items() if contains(text, *aliases)]
    weekday = contains(text, "weekday", "weekdays", "工作日", "平日")
    weekend = contains(text, "weekend", "weekends", "周末")
    named_days = [
        day
        for day, zh in zip(WEEKDAYS, "一二三四五六日", strict=True)
        if contains(text, day.lower(), day.lower() + "s", f"周{zh}", f"星期{zh}")
    ]
    if contains(text, "周天", "星期天") and "Sunday" not in named_days:
        named_days.append("Sunday")
    if len(named_days) > 1 and target is None:
        reject(
            "每次请选择一个星期或日类型。",
            "Choose one day of the week or day group per question.",
        )
    kind = (
        "Weekday"
        if weekday and not weekend
        else "Weekend"
        if weekend and not weekday
        else "All"
    )
    if named_days:
        kind = named_days[0]
    args = {"venue_keys": keys} if keys else {}
    broad = contains(
        text,
        "all",
        "five",
        "which",
        "five parks",
        "所有",
        "全部",
        "五个",
        "哪个",
        "哪些",
        "各公园",
        "哪里",
    )

    def require_park():
        if not keys and not broad:
            reject(
                "请写出项目里的公园名称，或指定查询全部场地。",
                "Name a park in the study, or ask about all parks.",
            )

    if contains(text, "episode", "episodes", "exceedance", "偏高", "超标", "连续高值"):
        require_park()
        threshold = re.search(r"(?:above|over|>|超过)\s*(\d+(?:\.\d+)?)", text)
        if threshold and float(threshold.group(1)) != 35:
            reject(
                "现有偏高事件按项目阈值 35 µg/m³ 计算。",
                "The published episode series uses the study threshold of 35 µg/m³.",
            )
        if seasons or weekday or weekend or named_days:
            reject(
                "偏高事件可以按年份筛选。请用年份和场地提问。",
                "Episode questions support a park and calendar year.",
            )
        return Question(
            "get_episodes", {**args, "years": years or None, "limit": 3}, chinese
        )
    if contains(
        text,
        "coverage",
        "distance",
        "nearest",
        "shared monitor",
        "same monitor",
        "覆盖",
        "共用",
        "共享",
        "距离",
        "多远",
        "最近站",
    ):
        require_park()
        return Question("coverage", args, chinese)
    if contains(
        text, "list parks", "which parks are included", "有哪些公园", "场地清单"
    ):
        return Question("list_venues", {}, chinese)
    am = contains(text, "morning", "早晨", "上午", "早上", "早晚") or bool(
        re.search(r"\bam\b", text)
    )
    pm = contains(text, "afternoon", "evening", "下午", "傍晚", "早晚") or bool(
        re.search(r"\bpm\b", text)
    )
    window = "morning" if am and not pm else "afternoon" if pm and not am else "both"
    best = contains(text, *BEST)
    current = contains(text, *CURRENT)
    future = target is not None or contains(
        text,
        "forecast",
        "next week",
        "in the future",
        "plan ahead",
        "未来",
        "预报",
        "下周",
    )
    historical_language = contains(
        text,
        "typically",
        "usually",
        "historically",
        "when",
        "what time",
        "best time",
        "通常",
        "一般",
        "什么时候",
        "几点",
        "哪个时段",
    )
    lowest = contains(text, "lowest", "cleanest", "最低", "最小")
    plan_visit = (
        best
        and not current
        and (historical_language or ((am or pm or kind != "All") and not lowest))
    )
    if future or plan_visit:
        if not target and (len(years) > 1 or len(seasons) > 1):
            reject(
                "每次请选择一个年份和季节。",
                "Choose one year and one season per question.",
            )
        if not (keys or broad or best or contains(text, "chicago", "芝加哥")):
            require_park()
        filters = (
            {"target_date": target.isoformat()}
            if target
            else {
                "season": seasons[0] if seasons else "All",
                "day_type": kind,
                "year": years[0] if years else None,
            }
        )
        return Question(
            "recommend_park",
            {**args, **filters, "mode": "historical", "window": window},
            chinese,
        )
    metric = (
        "aqi"
        if contains(text, "aqi", "空气质量指数")
        else ("pm25" if contains(text, "pm2.5", "pm25") else "auto")
    )
    if (current and (best or len(keys) > 1)) or (
        best
        and not (am or pm or seasons or years or kind != "All")
        and contains(text, "air", "aqi", "park", "parks", "空气", "公园", "去哪")
    ):
        return Question("recommend_park", {**args, "metric": metric}, chinese)
    if current or contains(text, "airnow", "purpleair"):
        require_park()
        if years or seasons:
            reject(
                "实时问题可查最新读数。历史时段比较请使用 EPA 历史数据问题。",
                "Ask for the latest readings or use a historical EPA comparison.",
            )
        return Question("live_conditions", args, chinese)
    if (
        am
        or pm
        or lowest
        or contains(text, "compare", "pm2.5", "pm25", "历史", "比较", "均值")
    ):
        if len(years) > 1 or len(seasons) > 1:
            reject(
                "请为每次比较选一个年份和季节，或使用全部年份和季节。",
                "Choose one year and season per comparison, or use all.",
            )
        require_park()
        return Question(
            "compare_venues",
            {
                **args,
                "season": seasons[0] if seasons else "All",
                "year": years[0] if years else None,
                "day_type": kind,
                "window": window,
            },
            chinese,
            lowest,
        )
    reject(
        "可询问公园早晚 PM2.5、监测覆盖、偏高事件或最新读数。",
        "Ask about park session PM2.5, monitor coverage, episodes, or latest readings.",
    )


def table(cols, rows):
    return "\n".join(
        [
            "| " + " | ".join(cols) + " |",
            "| " + " | ".join("---" for _ in cols) + " |",
            *("| " + " | ".join(map(str, row)) + " |" for row in rows),
        ]
    )


def measure(value, digits=2):
    return "—" if value is None else f"{value:.{digits}f}"


def answer_text(plan, result):
    zh = plan.chinese
    if plan.tool == "recommend_park":
        title, detail = present(result, chinese=zh)
        return f"**{title}**\n\n{detail}"
    if plan.tool == "compare_venues":
        values = result["window_means"]
        if not values:
            text = (
                "这组筛选没有共同观测日期。"
                if zh
                else "No shared observations for these filters."
            )
            outside = result["outside_historical_comparison"]
            return text + (" " + ", ".join(outside) if outside else "")
        windows = {
            "morning": "早晨" if zh else "Morning",
            "afternoon": "下午" if zh else "Afternoon",
        }
        best = min(values, key=lambda row: row["mean_pm25_ug_m3"])
        date_span = f"{best['first_date']} → {best['last_date']}"
        heading = (
            f"**{best['paired_days']} 个共同日期**（{date_span}）。"
            if zh
            else f"**{best['paired_days']} shared dates** ({date_span})."
        )
        if plan.lowest:
            label = f"{best['venue_name']} · {windows[best['session_window']]}"
            heading += (
                f"最低均值为 **{label} {best['mean_pm25_ug_m3']:.2f} µg/m³**。"
                if zh
                else f" Lowest mean **{label}, {best['mean_pm25_ug_m3']:.2f} µg/m³**."
            )
        cols = (
            ["场地", "时段", "均值（µg/m³）", "观测小时", "距离（km）"]
            if zh
            else ["Park", "Session", "Mean (µg/m³)", "Hours", "Distance (km)"]
        )
        rows = [
            [
                r["venue_name"],
                windows[r["session_window"]],
                measure(r["mean_pm25_ug_m3"]),
                r["observation_hours"],
                measure(r["epa_distance_km"]),
            ]
            for r in values
        ]
        notes = []
        if plan.args["window"] == "both" and result["afternoon_minus_morning"]:
            key = "下午减早晨" if zh else "Afternoon minus morning"
            notes.append(
                key
                + " · "
                + "；".join(
                    f"{r['venue_name']} {r['mean_diff_ug_m3']:+.2f} µg/m³"
                    for r in result["afternoon_minus_morning"]
                )
            )
        if any(r["shared_monitor"] for r in values):
            notes.append(
                "Garfield Park 和 Douglass Park 共用监测站。"
                if zh
                else "Garfield Park and Douglass Park share a monitoring series."
            )
        if result["outside_historical_comparison"]:
            notes.append(
                ("未纳入历史比较 · " if zh else "Outside cohort · ")
                + ", ".join(result["outside_historical_comparison"])
            )
        return "\n\n".join([heading, table(cols, rows), *notes])

    if plan.tool == "get_episodes":
        n = result["episode_count"]
        hours = result.get("elevated_observed_hours", 0)
        heading = (
            f"**{n} 次偏高事件**，共 {hours} 个观测小时。共用站点只计一次。"
            if zh
            else f"**{n} elevated episodes**, with {hours} observed hours. "
            "Each shared monitor counts once."
        )
        if result["episodes"]:
            cols = (
                ["芝加哥起始日期", "监测站", "观测小时"]
                if zh
                else ["Chicago start date", "Monitor", "Observed hours"]
            )
            heading += "\n\n" + table(
                cols,
                [
                    [r["start_local_date"], r["epa_monitor_key"], r["observed_hours"]]
                    for r in result["episodes"]
                ],
            )
        return heading

    if plan.tool == "live_conditions":
        cols = (
            ["场地", "来源", "读数", "芝加哥观测小时", "状态"]
            if zh
            else ["Park", "Source", "Reading", "Chicago observation hour", "Status"]
        )
        rows = []
        for r in result["venues"]:
            for source, name, reading, unit in (
                (
                    "purpleair",
                    "PurpleAir",
                    r["purpleair_corrected_pm25_ug_m3"],
                    "µg/m³",
                ),
                ("airnow", "AirNow", r["preliminary_nowcast_aqi"], "AQI"),
            ):
                label = r[f"{source}_freshness"]
                rows.append(
                    [
                        r["venue_name"],
                        name,
                        "—" if reading is None else f"{reading:g} {unit}",
                        local_time(r[f"{source}_hour_utc"]),
                        label.replace("_", " ") if label else "—",
                    ]
                )
        caption = (
            "AirNow 显示初步 NowCast AQI。"
            if zh
            else "AirNow uses preliminary NowCast AQI."
        )
        return table(cols, rows) + "\n\n" + caption

    cols = (
        ["场地", "历史覆盖", "EPA 监测站", "距离（km）", "共用站点"]
        if zh
        else ["Park", "Historical coverage", "EPA monitor", "Distance (km)", "Shared"]
    )
    status = {
        "primary": "主要",
        "exploratory": "探索",
        "coverage_gap_distance": "覆盖缺口",
    }
    return table(
        cols,
        [
            [
                r["venue_name"],
                status.get(r["historical_status"], r["historical_status"])
                if zh
                else r["historical_status"].replace("_", " "),
                r["epa_monitor_key"] or "—",
                measure(
                    r["epa_distance_km"]
                    if r["epa_distance_km"] is not None
                    else r.get("nearest_epa_distance_km")
                ),
                ("是" if zh else "Yes") if r["shared_monitor"] else "—",
            ]
            for r in result["venues"]
        ],
    )
