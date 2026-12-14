"""GitHub 数据源采集 — 纯标准库 urllib，零第三方依赖。

需要环境变量之一：GITHUB_PAT_CLASSIC / GITHUB_PAT_FINEGRAINED / GITHUB_TOKEN
（见 ~/.openclaw/secrets/credentials.env）

口径说明：活跃度用 GitHub「贡献数」（contributionsCollection），和 GitHub 个人主页的
贡献图一致；不用 commit 搜索接口——它只索引近一年、且有延迟（2026-12 实测个人主页近一年
7225 条贡献、其中提交 7108 条，搜索口径只有 7020 条）。

「累计贡献」：GitHub 贡献接口只覆盖近一年，所以累计值靠每日快照增量加算——每次采集把
「近一年贡献」与上一份快照比，新增的差值并入累计；累计值只增不减（周末/寒暑假把窗口里的
旧贡献挤出去也不会倒扣），同一天重复运行不会重复计数。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.github.com"
_TOKEN_KEYS = ("GITHUB_PAT_CLASSIC", "GITHUB_PAT_FINEGRAINED", "GITHUB_TOKEN")

# 看板时间窗口：1/7/30/365 天，都按「此刻往前」滚动，和 GitHub 个人主页一致。
WINDOWS = (("d1", 1), ("d7", 7), ("d30", 30), ("d365", 365))
_YEAR_BREAKDOWN = (
    " totalCommitContributions totalIssueContributions"
    " totalPullRequestContributions totalPullRequestReviewContributions"
)


class GitHubError(RuntimeError):
    """GitHub API 调用失败。"""


def _token() -> str:
    for key in _TOKEN_KEYS:
        value = os.environ.get(key)
        if value:
            return value
    raise GitHubError("缺少 GitHub token（GITHUB_PAT_CLASSIC / GITHUB_PAT_FINEGRAINED / GITHUB_TOKEN）")


def _request(req: urllib.request.Request, token: str, label: str) -> dict:
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("User-Agent", "data-dashboard")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # noqa: PERF203
        raise GitHubError(f"{label} → HTTP {e.code}：{e.read()[:200]!r}") from e
    except urllib.error.URLError as e:
        raise GitHubError(f"{label} → 网络错误：{e.reason}") from e


def _get(path: str, token: str, params: dict | None = None) -> dict:
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return _request(urllib.request.Request(url), token, f"GET {path}")


def _count(path: str, q: str, token: str) -> int:
    return int(_get(path, token, {"q": q}).get("total_count") or 0)


def _graphql(query: str, token: str) -> dict:
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(f"{API}/graphql", data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    data = _request(req, token, "POST /graphql")
    if data.get("errors"):
        messages = "; ".join(str(e.get("message")) for e in data["errors"])
        raise GitHubError(f"GraphQL 报错：{messages}")
    return data.get("data") or {}


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _year_window(now: datetime) -> tuple[datetime, datetime]:
    """近一年窗口：此刻往前 365 天（和 GitHub 个人主页的「in the last year」一致）。"""
    return now - timedelta(days=365), now


def _contributions(login: str, token: str, now: datetime) -> dict:
    """近 1/7/30/365 天贡献数 + 近一年贡献构成（提交 / issue / PR / 评审）。"""
    year_from, year_to = _year_window(now)
    parts = []
    for alias, days in WINDOWS:
        if alias == "d365":
            extra = _YEAR_BREAKDOWN
            start, end = _iso(year_from), _iso(year_to)
        else:
            extra = ""
            start, end = _iso(now - timedelta(days=days)), _iso(now)
        parts.append(
            f'{alias}: contributionsCollection(from: "{start}", to: "{end}") '
            f"{{ contributionCalendar {{ totalContributions }}{extra} }}"
        )
    query = '{ user(login: "%s") { %s } }' % (login, " ".join(parts))
    user = _graphql(query, token).get("user")
    if not user:
        raise GitHubError(f"GraphQL 查不到用户：{login}")

    def total(alias: str) -> int:
        calendar = (user.get(alias) or {}).get("contributionCalendar") or {}
        return int(calendar.get("totalContributions") or 0)

    result = {alias: total(alias) for alias, _ in WINDOWS}
    year = user.get("d365") or {}
    result["breakdown"] = {
        "commits": int(year.get("totalCommitContributions") or 0),
        "issues": int(year.get("totalIssueContributions") or 0),
        "pulls": int(year.get("totalPullRequestContributions") or 0),
        "reviews": int(year.get("totalPullRequestReviewContributions") or 0),
    }
    result["year_through"] = year_to.date().isoformat()
    return result


def _cumulative(year_total: int, through: str, previous: dict | None) -> tuple[int, str, int]:
    """累计贡献 = 上一份快照累计 + 近一年窗口新增；只增不减。

    返回 (total, total_through, total_added)。
    """
    prev = (previous or {}).get("contributions") or {}
    try:
        prev_total = int(prev.get("total") or 0)
    except (TypeError, ValueError):
        prev_total = 0
    prev_through = prev.get("total_through") or ""
    latest_through = max(prev_through, through) if prev_through else through
    total = max(prev_total, int(year_total))
    return total, latest_through, total - prev_total


def collect(previous: dict | None = None) -> dict:
    token = _token()
    now = datetime.now(timezone.utc)
    user = _get("/user", token)
    login = user["login"]

    repos = []
    page = 1
    while True:
        batch = _get(
            "/user/repos", token, {"per_page": 100, "sort": "pushed", "page": page}
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    top_starred = sorted(repos, key=lambda r: r.get("stargazers_count") or 0, reverse=True)[:10]
    recent_active = sorted(repos, key=lambda r: r.get("pushed_at") or "", reverse=True)[:10]

    contributions = _contributions(login, token, now)
    total, total_through, total_added = _cumulative(
        contributions["d365"], contributions["year_through"], previous
    )
    contributions.update(
        total=total, total_through=total_through, total_added=total_added
    )

    return {
        "source": "github",
        "user": {
            "login": login,
            "name": user.get("name"),
            "public_repos": user.get("public_repos"),
            "private_repos": user.get("total_private_repos"),
            "followers": user.get("followers"),
        },
        "repos": {
            "total": len(repos),
            "stars_total": sum(r.get("stargazers_count") or 0 for r in repos),
            "top_starred": [
                {"name": r["name"], "stars": r.get("stargazers_count") or 0, "private": r.get("private", False)}
                for r in top_starred
                if (r.get("stargazers_count") or 0) > 0
            ],
            "recent_active": [
                {"name": r["name"], "pushed_at": (r.get("pushed_at") or "")[:10], "private": r.get("private", False)}
                for r in recent_active
            ],
        },
        "contributions": contributions,
        "open_pr": _count("/search/issues", f"author:{login} is:pr is:open", token),
        "open_issue": _count("/search/issues", f"author:{login} is:issue is:open", token),
        "collected_at": now.isoformat(),
    }
