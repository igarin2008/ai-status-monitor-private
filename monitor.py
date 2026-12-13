#!/usr/bin/env python3
"""
AI Status Monitor
各社 AI サービスの稼働状況を監視し、変化があれば Discord に通知します。

対応サービス (Statuspage.io 互換 API):
  - Anthropic (Claude)
  - OpenAI (ChatGPT / GPT-4)
  - Mistral AI
  - Cohere
  - Together AI

対応サービス (独自形式):
  - Google Cloud (Vertex AI)
"""

import json
import os
import time
from datetime import datetime, timezone

import requests

# ─────────────────────────────────────────
# 設定
# ─────────────────────────────────────────

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")

# 監視するサービス
# api  : Statuspage.io の summary エンドポイント
# page : ステータスページの URL (embed リンク用)
AI_SERVICES: dict[str, dict] = {
    "Anthropic (Claude)": {
        "api":   "https://status.anthropic.com/api/v2/summary.json",
        "page":  "https://status.anthropic.com",
        "emoji": "🟣",
    },
    "OpenAI (GPT / DALL-E)": {
        "api":   "https://status.openai.com/api/v2/summary.json",
        "page":  "https://status.openai.com",
        "emoji": "⚫",
    },
    "Mistral AI": {
        "api":   "https://mistralstatus.com/api/v2/summary.json",
        "page":  "https://mistralstatus.com",
        "emoji": "🟠",
    },
    "Cohere": {
        "api":   "https://status.cohere.com/api/v2/summary.json",
        "page":  "https://status.cohere.com",
        "emoji": "🔵",
    },
    "Together AI": {
        "api":   "https://status.together.ai/api/v2/summary.json",
        "page":  "https://status.together.ai",
        "emoji": "🟡",
    },
}

# 前回ステータスを保存するファイル
STATE_FILE = "ai_status_state.json"

# Google Cloud 設定 (独自形式)
GOOGLE_CLOUD_API  = "https://status.cloud.google.com/incidents.json"
GOOGLE_CLOUD_PAGE = "https://status.cloud.google.com"

'''
# 監視対象の Google プロダクト ID
# 空セットにすると全プロダクトを対象にする
# Vertex AI Online Prediction のみ監視する例:
#   GOOGLE_WATCH_PRODUCTS = {"sdXM79fz1FS6ekNpu37K"}
GOOGLE_WATCH_PRODUCTS: set[str] = {
    "sdXM79fz1FS6ekNpu37K",  # Vertex AI Online Prediction
}
'''

GOOGLE_WATCH_PRODUCTS = set()

# Discord embed カラー (整数値)
STATUS_COLORS = {
    "none":     0x00D26A,  # 緑  ─ 正常
    "minor":    0xFFCC00,  # 黄  ─ 軽微な障害
    "major":    0xFF7600,  # 橙  ─ 重大な障害
    "critical": 0xFF0000,  # 赤  ─ 致命的障害
}

STATUS_JP = {
    "none":     "✅ 正常稼働",
    "minor":    "⚠️ 軽微な障害",
    "major":    "🔶 重大な障害",
    "critical": "🔴 致命的障害",
}


# ─────────────────────────────────────────
# ステータス取得
# ─────────────────────────────────────────

def load_state() -> dict:
    """前回チェック時のステータスを JSON ファイルから読み込む"""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(state: dict) -> None:
    """今回のステータスを JSON ファイルに書き込む"""
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def fetch_status(url: str) -> dict | None:
    """Statuspage.io の summary API を叩いてレスポンスを返す"""
    try:
        r = requests.get(
            url,
            timeout=10,
            headers={"User-Agent": "AI-Status-Monitor/1.0"},
        )
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"    ⚠  取得エラー: {e}")
        return None


# ─────────────────────────────────────────
# Discord Embed 構築
# ─────────────────────────────────────────

def build_embed(
    name: str,
    info: dict,
    old_indicator: str,
    data: dict,
) -> dict:
    """Discord の Embed オブジェクトを構築して返す"""

    indicator   = data["status"]["indicator"]
    description = data["status"]["description"]
    incidents   = data.get("incidents", [])
    components  = data.get("components", [])

    color     = STATUS_COLORS.get(indicator, 0x95A5A6)
    old_label = STATUS_JP.get(old_indicator, old_indicator)
    new_label = STATUS_JP.get(indicator, indicator)
    fields    = []

    # ── ステータス変化フィールド ──────────────────
    if old_indicator and old_indicator != indicator:
        fields.append({
            "name":   "📊 ステータス変化",
            "value":  f"{old_label}  →  **{new_label}**",
            "inline": False,
        })
    else:
        fields.append({
            "name":   "📊 ステータス",
            "value":  new_label,
            "inline": True,
        })

    # ── 進行中のインシデント ──────────────────────
    if incidents:
        inc   = incidents[0]
        title = inc.get("name", "インシデント")
        upds  = inc.get("incident_updates", [])
        body  = upds[0].get("body", "詳細なし") if upds else "詳細なし"
        if len(body) > 250:
            body = body[:247] + "…"
        fields.append({
            "name":   f"🚨 {title}",
            "value":  body,
            "inline": False,
        })

    # ── 影響を受けているコンポーネント ────────────
    degraded = [
        c for c in components
        if c.get("status", "operational") != "operational"
    ]
    if degraded:
        lines = "\n".join(
            f"• **{c['name']}** — {c.get('status', '?')}"
            for c in degraded[:6]
        )
        fields.append({
            "name":   "⚙️ 影響コンポーネント",
            "value":  lines,
            "inline": False,
        })

    ts = datetime.now(timezone.utc)
    return {
        "title":       f"{info['emoji']} {name}",
        "description": description,
        "color":       color,
        "fields":      fields,
        "url":         info["page"],
        "timestamp":   ts.isoformat(),
        "footer": {
            "text": f"AI Status Monitor  •  {ts.strftime('%Y-%m-%d %H:%M UTC')}",
        },
    }


# ─────────────────────────────────────────
# Google Cloud (独自形式)
# ─────────────────────────────────────────

def fetch_google_cloud_incidents() -> list[dict] | None:
    """Google Cloud のアクティブなインシデントを取得する"""
    try:
        r = requests.get(
            GOOGLE_CLOUD_API,
            timeout=15,
            headers={"User-Agent": "AI-Status-Monitor/1.0"},
        )
        r.raise_for_status()
        all_incidents = r.json()
    except Exception as e:
        print(f"    ⚠  取得エラー: {e}")
        return None

    # currently_affected_locations が空でないもの = まだ影響中
    active = [
        inc for inc in all_incidents
        if inc.get("currently_affected_locations")
    ]

    # 特定プロダクトのみに絞る (GOOGLE_WATCH_PRODUCTS が空なら全件)
    if GOOGLE_WATCH_PRODUCTS:
        active = [
            inc for inc in active
            if any(
                p["id"] in GOOGLE_WATCH_PRODUCTS
                for p in inc.get("affected_products", [])
            )
        ]

    return active


def build_google_embed(
    new_incidents: list[dict],
    resolved_names: list[str],
) -> dict:
    """Google Cloud 用の Discord Embed を構築する"""
    fields = []

    # 新規インシデント
    for inc in new_incidents[:3]:
        service = inc.get("service_name", "Google Cloud")
        desc    = inc.get("external_desc", "詳細なし")
        if len(desc) > 200:
            desc = desc[:197] + "…"
        locs = ", ".join(
            loc["title"]
            for loc in inc.get("currently_affected_locations", [])[:3]
        )
        value = f"{desc}\n📍 {locs}" if locs else desc
        fields.append({
            "name":   f"🚨 新規インシデント: {service}",
            "value":  value,
            "inline": False,
        })

    # 解消されたインシデント
    if resolved_names:
        fields.append({
            "name":   "✅ 解消されたインシデント",
            "value":  "\n".join(f"• {n}" for n in resolved_names[:5]),
            "inline": False,
        })

    color = 0xFF7600 if new_incidents else 0x00D26A
    desc  = f"{len(new_incidents)} 件の新規インシデント" if new_incidents else "インシデント解消"

    ts = datetime.now(timezone.utc)
    return {
        "title":       "☁️ Google Cloud (Vertex AI)",
        "description": desc,
        "color":       color,
        "fields":      fields,
        "url":         GOOGLE_CLOUD_PAGE,
        "timestamp":   ts.isoformat(),
        "footer": {
            "text": f"AI Status Monitor  •  {ts.strftime('%Y-%m-%d %H:%M UTC')}",
        },
    }


# ─────────────────────────────────────────
# Discord 送信
# ─────────────────────────────────────────

def send_discord(embeds: list[dict]) -> None:
    """Discord Webhook に Embed を送信する (最大 10 個ずつ)"""
    if not DISCORD_WEBHOOK_URL:
        print("⚠  DISCORD_WEBHOOK_URL が未設定のため通知をスキップします")
        return

    for chunk in [embeds[i : i + 10] for i in range(0, len(embeds), 10)]:
        payload = {
            "username": "AI Status Monitor",
            "embeds":   chunk,
        }
        try:
            r = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
            r.raise_for_status()
            print(f"  📨 Discord に {len(chunk)} 件送信しました")
        except requests.HTTPError as e:
            # 例外メッセージには Webhook の URL が入るため、ステータスコードだけ出す
            print(f"  ❌ Discord 送信エラー: HTTP {e.response.status_code}")
        except Exception as e:
            # 接続エラーなどのメッセージにも URL の一部が入るため、種類だけ出す
            print(f"  ❌ Discord 送信エラー: {type(e).__name__}")
        time.sleep(0.5)


# ─────────────────────────────────────────
# メイン
# ─────────────────────────────────────────

def main() -> None:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n{'='*52}")
    print(f"  AI Status Monitor  {now_str}")
    print(f"{'='*52}")

    state     = load_state()
    new_state: dict = {}
    embeds:    list  = []

    for name, info in AI_SERVICES.items():
        print(f"\n{info['emoji']}  {name}")
        data = fetch_status(info["api"])

        if data is None:
            # 取得失敗時は前回の状態を引き継ぐ
            if name in state:
                new_state[name] = state[name]
            continue

        indicator     = data["status"]["indicator"]
        old           = state.get(name, {})
        old_indicator = old.get("indicator", "")

        is_first_check = old_indicator == ""
        status_changed = not is_first_check and old_indicator != indicator
        already_broken = is_first_check and indicator != "none"

        label  = STATUS_JP.get(indicator, indicator)
        reason = ""
        if status_changed:
            reason = "  ★ 変化あり！"
        elif already_broken:
            reason = "  ★ 初回チェック時すでに障害中"

        print(f"    → {label}{reason}")

        # 通知条件:
        #   - 通常時: 前回からステータスが変化した
        #   - 初回時: すでに障害中 (none 以外)
        if status_changed or already_broken:
            embeds.append(build_embed(name, info, old_indicator, data))

        new_state[name] = {
            "indicator":   indicator,
            "description": data["status"]["description"],
            "checked_at":  datetime.now(timezone.utc).isoformat(),
        }
        time.sleep(0.3)

    # ── Google Cloud (独自形式) ─────────────────────
    print("\n☁️  Google Cloud (Vertex AI)")
    gc_data = fetch_google_cloud_incidents()

    if gc_data is not None:
        old_gc    = state.get("Google Cloud", {})
        old_ids   = set(old_gc.get("active_incident_ids", []))
        new_ids   = {inc["id"] for inc in gc_data}

        new_ones       = [inc for inc in gc_data if inc["id"] not in old_ids]
        resolved_ids   = old_ids - new_ids
        resolved_names = [
            old_gc.get("incident_names", {}).get(iid, iid)
            for iid in resolved_ids
        ]

        is_first_gc    = not old_gc
        status_changed = not is_first_gc and (new_ones or resolved_ids)
        already_broken = is_first_gc and bool(gc_data)

        if gc_data:
            print(f"    → ⚠️  {len(gc_data)} 件のアクティブインシデント" +
                  ("  ★ 変化あり！" if status_changed else
                   "  ★ 初回チェック時すでに障害中" if already_broken else ""))
        else:
            print("    → ✅ 正常稼働")

        if status_changed or already_broken:
            embed_incidents = new_ones if status_changed else gc_data
            embeds.append(build_google_embed(embed_incidents, resolved_names))

        new_state["Google Cloud"] = {
            "active_incident_ids": list(new_ids),
            "incident_names": {
                inc["id"]: inc.get("service_name", inc["id"])
                for inc in gc_data
            },
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    elif "Google Cloud" in state:
        new_state["Google Cloud"] = state["Google Cloud"]

    print()
    if embeds:
        send_discord(embeds)
    else:
        print("  ℹ  変化なし — 通知は送りませんでした")

    save_state(new_state)
    print("\n完了\n")


if __name__ == "__main__":
    main()
