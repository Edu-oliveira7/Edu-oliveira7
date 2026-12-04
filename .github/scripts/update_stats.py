#!/usr/bin/env python3
"""Gera assets/bento-github.svg (960px) com métricas reais do GitHub via GraphQL API."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

ROOT_DIR = Path(__file__).resolve().parents[2]
OUTPUT_SVG = ROOT_DIR / "assets" / "bento-github.svg"

USERNAME = os.environ.get("GITHUB_USERNAME", "Edu-oliveira7")
LANG_PALETTE = ["#FF6B2C", "#FFC857", "#E93B4E", "#7BD389"]
HEAT_PALETTE = ["#1A1622", "#5C2420", "#A82848", "#FF6B2C", "#FFC857"]

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    followers {
      totalCount
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_github_stats(username: str, token: str) -> dict:
    """Consulta a API GraphQL do GitHub e agrega métricas, linguagens e semanas."""
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{username}-profile-updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    if "errors" in body:
        raise RuntimeError(f"Erro GraphQL: {body['errors']}")

    user = body["data"]["user"]
    repos = user["repositories"]
    repo_nodes = repos["nodes"] or []

    total_stars = sum(node.get("stargazerCount", 0) for node in repo_nodes)

    lang_sizes: dict[str, int] = {}
    for node in repo_nodes:
        edges = (node.get("languages") or {}).get("edges") or []
        for edge in edges:
            name = edge["node"]["name"]
            lang_sizes[name] = lang_sizes.get(name, 0) + edge.get("size", 0)

    total_bytes = sum(lang_sizes.values())
    sorted_langs = sorted(lang_sizes.items(), key=lambda item: item[1], reverse=True)
    top_langs = []
    if total_bytes > 0:
        for idx, (name, size) in enumerate(sorted_langs[:4]):
            pct = (size / total_bytes) * 100
            top_langs.append({"name": name, "pct": pct, "color": LANG_PALETTE[idx % len(LANG_PALETTE)]})

    calendar = user["contributionsCollection"]["contributionCalendar"]
    weeks = calendar.get("weeks") or []

    all_days = [day for week in weeks for day in week.get("contributionDays", [])]
    streak = compute_current_streak(all_days)
    recent_weeks = weeks[-52:]

    return {
        "contributions": str(calendar.get("totalContributions", 0)),
        "repos": str(repos.get("totalCount", 0)),
        "stars": str(total_stars),
        "streak": f"{streak}d",
        "top_langs": top_langs,
        "recent_weeks": recent_weeks,
        "synced_label": dt.datetime.now(dt.timezone.utc).strftime("SYNC %d/%m"),
        "is_synced": True,
    }


def compute_current_streak(days: list[dict]) -> int:
    """Calcula a sequência atual de dias consecutivos com contribuições."""
    if not days:
        return 0
    ordered = sorted(days, key=lambda d: d["date"], reverse=True)
    # Permite que o dia atual ainda não tenha commit sem zerar a sequência de ontem.
    start_idx = 0
    if ordered[0]["contributionCount"] == 0 and len(ordered) > 1:
        start_idx = 1

    streak = 0
    for day in ordered[start_idx:]:
        if day["contributionCount"] > 0:
            streak += 1
        else:
            break
    return streak


def build_pending_stats() -> dict:
    """Estado inicial limpo antes da primeira execução do workflow no GitHub."""
    empty_weeks = [
        {"contributionDays": [{"contributionCount": 0, "date": ""} for _ in range(7)]}
        for _ in range(52)
    ]
    return {
        "contributions": "--",
        "repos": "--",
        "stars": "--",
        "streak": "--",
        "top_langs": [],
        "recent_weeks": empty_weeks,
        "synced_label": "AUTO-SYNC",
        "is_synced": False,
    }


def heat_color(count: int, max_count: int) -> str:
    """Mapeia quantidade de contribuições para a escala Sunset Dark."""
    if count <= 0 or max_count <= 0:
        return HEAT_PALETTE[0]
    ratio = count / max_count
    if ratio <= 0.25:
        return HEAT_PALETTE[1]
    if ratio <= 0.50:
        return HEAT_PALETTE[2]
    if ratio <= 0.75:
        return HEAT_PALETTE[3]
    return HEAT_PALETTE[4]


def render_svg(stats: dict) -> str:
    """Renderiza o card SVG 960x382 no padrão visual Bento Sunset Dark."""
    kpis = [
        ("CONTRIBUIÇÕES (12M)", stats["contributions"], "#FF6B2C"),
        ("REPOSITÓRIOS", stats["repos"], "#F4E3C1"),
        ("ESTRELAS", stats["stars"], "#FFC857"),
        ("SEQUÊNCIA ATUAL", stats["streak"], "#7BD389"),
    ]

    kpi_svg = []
    for idx, (label, value, color) in enumerate(kpis):
        x = 32 + idx * 228
        kpi_svg.append(
            f'  <g transform="translate({x}, 68)">\n'
            f'    <rect width="212" height="74" rx="13" fill="#14121A" stroke="#25202E" stroke-width="1"/>\n'
            f'    <text x="18" y="38" font-family="\'Segoe UI\', system-ui, Arial, sans-serif" font-size="28" font-weight="800" fill="{color}">{escape(value)}</text>\n'
            f'    <text x="18" y="60" font-family="\'Cascadia Code\', ui-monospace, monospace" font-size="11.5" font-weight="600" letter-spacing="0.5" fill="#8E96A3">{escape(label)}</text>\n'
            f'  </g>'
        )

    # Barra de linguagens (largura 896px)
    langs = stats["top_langs"]
    bar_segments = []
    legend_items = []
    if langs:
        total_pct = sum(item["pct"] for item in langs) or 100.0
        cursor = 0.0
        for idx, lang in enumerate(langs):
            seg_w = (lang["pct"] / total_pct) * 896.0
            bar_segments.append(
                f'      <rect x="{cursor:.2f}" y="0" width="{seg_w + 0.5:.2f}" height="12" fill="{lang["color"]}"/>'
            )
            cursor += seg_w

            lx = 32 + idx * 224
            legend_items.append(
                f'  <circle cx="{lx + 6}" cy="204" r="5" fill="{lang["color"]}"/>\n'
                f'  <text x="{lx + 18}" y="209" font-family="\'Cascadia Code\', ui-monospace, monospace" font-size="13.5" fill="#DCE0E6">{escape(lang["name"])} {lang["pct"]:.0f}%</text>'
            )
    else:
        bar_segments.append('      <rect x="0" y="0" width="896" height="12" fill="#1F1B28"/>')
        legend_items.append(
            '  <text x="32" y="209" font-family="\'Cascadia Code\', ui-monospace, monospace" font-size="13" fill="#8E96A3">Aguardando primeira sincronização automática via GitHub Actions</text>'
        )

    # Heatmap de 52 semanas (7 dias cada)
    weeks = stats["recent_weeks"]
    max_count = max(
        (day.get("contributionCount", 0) for week in weeks for day in week.get("contributionDays", [])),
        default=0,
    )
    heat_cells = []
    start_x = 40
    start_y = 246
    for col_idx, week in enumerate(weeks[-52:]):
        cx = start_x + col_idx * 17
        days = week.get("contributionDays", [])
        for row_idx in range(7):
            cy = start_y + row_idx * 17
            count = days[row_idx].get("contributionCount", 0) if row_idx < len(days) else 0
            fill = heat_color(count, max_count)
            heat_cells.append(f'    <rect x="{cx}" y="{cy}" width="12" height="12" rx="2.5" fill="{fill}"/>')

    legend_squares = []
    for idx, color in enumerate(HEAT_PALETTE):
        sx = 808 + idx * 16
        legend_squares.append(f'  <rect x="{sx}" y="220" width="11" height="11" rx="2.5" fill="{color}"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="382" viewBox="0 0 960 382" role="img" aria-label="Telemetria GitHub de {escape(USERNAME)}">
  <defs>
    <linearGradient id="ghBg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#0E0D13"/>
      <stop offset="1" stop-color="#16121B"/>
    </linearGradient>
    <linearGradient id="ghAccent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#FFC857"/>
      <stop offset="1" stop-color="#FF6B2C"/>
    </linearGradient>
    <clipPath id="langBarClip">
      <rect x="0" y="0" width="896" height="12" rx="6"/>
    </clipPath>
  </defs>

  <rect x="0.75" y="0.75" width="958.5" height="380.5" rx="18" fill="url(#ghBg)" stroke="#2A2433" stroke-width="1.5"/>
  <rect x="32" y="0" width="140" height="3" rx="1.5" fill="url(#ghAccent)"/>

  <!-- Header -->
  <text x="32" y="44" font-family="'Cascadia Code', 'JetBrains Mono', ui-monospace, monospace" font-size="15" font-weight="700" letter-spacing="1.2" fill="#FFC857">02 // TELEMETRIA GITHUB</text>
  <rect x="774" y="24" width="154" height="28" rx="14" fill="#1C1824" stroke="#2F283A" stroke-width="1"/>
  <circle cx="792" cy="38" r="4" fill="#7BD389"/>
  <text x="858" y="42.5" text-anchor="middle" font-family="'Cascadia Code', 'JetBrains Mono', ui-monospace, monospace" font-size="12" font-weight="600" fill="#F4E3C1">{escape(stats["synced_label"])}</text>

  <!-- KPI Tiles -->
{chr(10).join(kpi_svg)}

  <!-- Top Linguagens -->
  <text x="32" y="164" font-family="'Cascadia Code', ui-monospace, monospace" font-size="12.5" font-weight="700" letter-spacing="0.8" fill="#8E96A3">TOP LINGUAGENS</text>
  <g transform="translate(32, 174)" clip-path="url(#langBarClip)">
{chr(10).join(bar_segments)}
  </g>
{chr(10).join(legend_items)}

  <!-- Heatmap -->
  <text x="32" y="232" font-family="'Cascadia Code', ui-monospace, monospace" font-size="12.5" font-weight="700" letter-spacing="0.8" fill="#8E96A3">PULSO · ÚLTIMAS 52 SEMANAS</text>
  <text x="800" y="231" text-anchor="end" font-family="'Cascadia Code', ui-monospace, monospace" font-size="11.5" fill="#7B828F">Menos</text>
{chr(10).join(legend_squares)}
  <text x="892" y="231" font-family="'Cascadia Code', ui-monospace, monospace" font-size="11.5" fill="#7B828F">Mais</text>

  <g>
{chr(10).join(heat_cells)}
  </g>
</svg>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Atualiza assets/bento-github.svg")
    parser.add_argument("--init", action="store_true", help="Gera SVG inicial sem chamar a API.")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if args.init:
        stats = build_pending_stats()
    elif not token:
        print("GITHUB_TOKEN ausente; mantendo estado inicial sem sobrescrever com dados falsos.", file=sys.stderr)
        stats = build_pending_stats()
    else:
        try:
            stats = fetch_github_stats(USERNAME, token)
        except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError, KeyError) as exc:
            print(f"Falha ao consultar GitHub API: {exc}", file=sys.stderr)
            return 1

    OUTPUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_SVG.write_text(render_svg(stats), encoding="utf-8")
    print(f"SVG gerado em {OUTPUT_SVG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
