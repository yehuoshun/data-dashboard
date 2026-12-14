"""GitHub 数据源采集 — 纯标准库 urllib，零第三方依赖。

需要环境变量之一：GITHUB_PAT_CLASSIC / GITHUB_PAT_FINEGRAINED / GITHUB_TOKEN
（见 ~/.openclaw/secrets/credentials.env）

口径说明：活跃度统一用 GitHub「贡献数」（contributionsCollection），而不是 commit 搜索接口。
搜索接口只索引近一年、且有延迟，和 GitHub 个人主页的贡献图对不上（2026-12 实测：
个人主页近一年 7225 条贡献，其中提交 7108 条，而搜索口径只有 7020 条）。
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

# 看板时间窗口：1/7/30/365 天；365 天那次顺带拆出贡献构成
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


def _contributions(login: str, token: str, now: datetime) -> dict:
    """近 1/7/30/365 天贡献数 + 近一年贡献构成（提交 / issue / PR / 评审）。"""
    end = _iso(now)
    parts = []
    for alias, days in WINDOWS:
        start = _iso(now - timedelta(days=days))
        extra = _YEAR_BREAKDOWN if alias == "d365" else ""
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
    return result


def collect() -> dict:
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
        "contributions": _contributions(login, token, now),
        "open_pr": _count("/search/issues", f"author:{login} is:pr is:open", token),
        "open_issue": _count("/search/issues", f"author:{login} is:issue is:open", token),
        "collected_at": now.isoformat(),
    }
