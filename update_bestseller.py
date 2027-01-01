import datetime
import html
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import requests
from playwright.sync_api import sync_playwright

CATEGORIES = [
    ("korean", "korean-novel", "국내소설"),
    ("total", "", "종합"),
    ("foreign", "foreign-novel", "외국소설"),
    ("essay", "essay", "에세이"),
    ("economics", "economics", "경제·경영"),
    ("self", "self-help", "자기계발"),
    ("humanities", "humanities", "인문"),
    ("science", "science", "과학"),
]

PERIODS = [
    ("weekly", "주간"),
    ("monthly", "월간"),
    ("annual", "연간"),
]
TARGET_PER_CAT = 30
MIN_TOTAL_BOOKS = 50
CACHE_PATH = Path("cache.json")
TEMPLATE_PATH = Path("template.html")
OUTPUT_PATH = Path("index.html")


EXTRACT_JS = """
() => {
  const seen = new Set();
  const items = [];
  // 지연 로딩 placeholder(data:, 빈 값)를 피해 실제 표지 주소를 고름
  const pickCover = (img) => {
    if (!img) return '';
    const fromSrcset = (img.getAttribute('srcset') || img.getAttribute('data-srcset') || '')
      .split(',')[0].trim().split(' ')[0];
    const candidates = [
      img.getAttribute('data-src'),
      img.getAttribute('data-original'),
      img.getAttribute('data-lazy-src'),
      img.currentSrc,
      img.getAttribute('src'),
      fromSrcset,
    ];
    for (const c of candidates) {
      if (c && !c.startsWith('data:') && !/blank|placeholder|loading/i.test(c)) {
        return c.startsWith('//') ? 'https:' + c : c;
      }
    }
    return '';
  };
  document.querySelectorAll('li').forEach((li) => {
    // 머리말·사이드바·푸터 안의 추천 상품은 건너뜀
    if (li.closest('header, footer, nav, aside')) return;
    // 상품 여러 개를 감싼 바깥 li는 건너뛰고, 상품 1개짜리 li만 사용
    const pids = new Set(
      Array.from(li.querySelectorAll('a.prod_link[href*="/detail/S"]'))
        .map(a => ((a.getAttribute('href') || '').match(/(S\\d{12})/) || [])[1])
        .filter(Boolean)
    );
    if (pids.size !== 1) return;
    const titleLink = Array.from(li.querySelectorAll('a.prod_link[href*="/detail/S"]'))
      .find(a => a.innerText.trim() && a.innerText.trim() !== '새창보기');
    if (!titleLink) return;
    const href = titleLink.getAttribute('href') || '';
    const m = href.match(/(S\\d{12})/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    const pid = m[1];
    const img = li.querySelector('a.prod_link img');
    const metaEl = li.querySelector('.line-clamp-2.text-gray-800');
    const originEl = li.querySelector('s.text-gray-700');
    const pEls = Array.from(li.querySelectorAll('p'))
      .map(p => p.innerText.trim())
      .filter(t => t.length > 20 && !t.includes('도착'));
    const text = li.innerText;
    const priceM = text.match(/(\\d{1,3}(?:,\\d{3})+\\s*원)/);
    const ratingM = text.match(/(\\d+\\.\\d+|\\d+)\\s*\\(([\\d,]+)개의 리뷰\\)/);
    const moodM = text.match(/(최고예요|재밌어요|도움돼요|힐링돼요|추천해요|고마워요|집중돼요|좋아해요|공감돼요)/);
    items.push({
      pid,
      title: titleLink.innerText.trim(),
      cover: pickCover(img),
      meta: metaEl ? metaEl.innerText.trim().replace(/\\s+/g, ' ') : '',
      price_now: priceM ? priceM[1].replace(/\\s+/g, '') : '',
      price_origin: originEl ? originEl.innerText.trim() : '',
      score: ratingM ? ratingM[1] : '',
      review_count: ratingM ? `(${ratingM[2]})` : '',
      intro: pEls[0] || '',
      mood: moodM ? moodM[1] : '',
      url: 'https://product.kyobobook.co.kr/detail/' + pid,
    });
  });
  return items;
}
"""


def load_cache() -> Dict[str, dict]:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: Dict[str, dict]) -> None:
    CACHE_PATH.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def enrich_with_claude(book: dict, api_key: str) -> Optional[dict]:
    """ANTHROPIC_API_KEY가 있으면 첫 줄 훅, 3~4문장 소개, 독자 한줄평을 생성합니다. 실패 시 None 반환."""
    prompt = (
        f"다음 교보문고 베스트셀러 도서의 짧은 소개를 JSON으로 작성해 주세요.\n"
        f"제목: {book['title']}\n"
        f"저자/출판: {book['meta']}\n"
        f"교보문고 소개: {book.get('intro', '')}\n\n"
        f"응답 형식 (순수 JSON만 출력):\n"
        f'{{"hook": "“강렬한 한 줄 훅”", "desc": "읽고 싶어지는 3~4문장 소개", "review": "“공감 가는 독자 한줄평”"}}'
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-haiku-5-5",
                "max_tokens": 400,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=20,
        )
        if resp.status_code == 200:
            text = resp.json()["content"][0]["text"]
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                data = json.loads(m.group(0))
                if data.get("desc"):
                    return {
                        "hook": data.get("hook", ""),
                        "desc": data["desc"],
                        "review": data.get("review", ""),
                    }
        else:
            print(f"Claude API status {resp.status_code} for {book['pid']}: {resp.text[:200]}")
    except Exception as e:
        print(f"Claude enrich failed for {book['pid']}: {e}")
    return None


def scrape_kyobobook() -> Dict[str, List[dict]]:
    collected: Dict[str, List[dict]] = {key: [] for key, _, _ in CATEGORIES}
    seen_per_cat: Dict[str, set] = {key: set() for key, _, _ in CATEGORIES}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="ko-KR",
        )
        page = context.new_page()

        def collect(url: str, key: str, period_label: str) -> None:
            if len(collected[key]) >= TARGET_PER_CAT:
                return
            print(f"Fetching {period_label}/{key}: {url}")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            try:
                page.wait_for_selector('a.prod_link[href*="/detail/S"]', timeout=15000)
                page.wait_for_timeout(800)
            except Exception:
                print(f"  -> timeout waiting for book list on {url}")
                return

            rows = page.evaluate(EXTRACT_JS)
            for row in rows:
                # 목록의 상태 배지 문구('예약판매' 등)가 제목 앞에 붙어 들어오는 경우 제거
                row["title"] = re.sub(r"^(?:예약판매|새창보기)\s*", "", row["title"]).strip()
                pid = row["pid"]
                if pid in seen_per_cat[key]:
                    continue
                seen_per_cat[key].add(pid)
                row["cat_rank"] = len(collected[key]) + 1
                row["period_label"] = period_label
                collected[key].append(row)
                if len(collected[key]) >= TARGET_PER_CAT:
                    break

        for period, period_label in PERIODS:
            for key, slug, _ in CATEGORIES:
                if slug:
                    url = f"https://store.kyobobook.co.kr/bestseller/total/{period}/{slug}?page=1&per=30"
                else:
                    url = f"https://store.kyobobook.co.kr/bestseller/total/{period}?page=1&per=50"
                collect(url, key, period_label)

        # 주간·월간·연간을 합쳐도 30권이 안 차면(예: 새해 첫날이라 연간 차트가 비어 있을 때)
        # 지난달 월간 차트(ymw=YYYYMM)로 부족분을 이어서 채움
        kst = datetime.timezone(datetime.timedelta(hours=9))
        cursor = datetime.datetime.now(kst).date().replace(day=1)
        for _ in range(4):
            cursor = (cursor - datetime.timedelta(days=1)).replace(day=1)
            ymw = cursor.strftime("%Y%m")
            for key, slug, _ in CATEGORIES:
                if not slug or len(collected[key]) >= TARGET_PER_CAT:
                    continue
                url = f"https://store.kyobobook.co.kr/bestseller/total/monthly/{slug}?page=1&per=30&ymw={ymw}"
                collect(url, key, "월간")

        browser.close()
    return collected


def build_cards_html(collected: Dict[str, List[dict]], cache: Dict[str, dict]) -> tuple[str, int]:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    merged: Dict[str, dict] = {}
    cat_labels = {key: label for key, _, label in CATEGORIES}

    for key, _, _ in CATEGORIES:
        for item in collected[key]:
            pid = item["pid"]
            if pid not in merged:
                merged[pid] = {
                    **item,
                    "tags": [],
                    "ranks": {},
                    "periods": {},
                    "primary_cat": cat_labels[key],
                }
            if key not in merged[pid]["tags"]:
                merged[pid]["tags"].append(key)
            merged[pid]["ranks"][key] = item["cat_rank"]
            merged[pid]["periods"][key] = item["period_label"]

    cards = []
    for pid, book in merged.items():
        if pid in cache:
            copy = cache[pid]
        else:
            enriched = enrich_with_claude(book, api_key) if api_key else None
            if enriched:
                cache[pid] = enriched
                copy = enriched
            else:
                copy = {
                    "hook": "",
                    "desc": book.get("intro") or f"{book['meta']}에서 출간한 도서입니다.",
                    "review": "",
                }

        tags_str = " ".join(book["tags"])
        rank_attrs = " ".join(f'data-rank-{k}="{v}"' for k, v in book["ranks"].items())
        first_cat = book["tags"][0]
        first_rank = book["ranks"][first_cat]

        pills = []
        for k, v in book["ranks"].items():
            p_label = book["periods"].get(k, "주간")
            suffix = f" ({p_label})" if p_label != "주간" else ""
            pills.append(f'<span class="store-pill">{cat_labels[k]} {v}위{suffix}</span>')
        pills_html = "".join(pills)

        mood_badge = (
            f'<span class="badge badge-mood">{html.escape(book["mood"])}</span>'
            if book.get("mood")
            else ""
        )
        total_badge = (
            f'<span class="badge badge-top3">종합 {book["ranks"]["total"]}위</span>'
            if "total" in book["ranks"]
            else ""
        )
        hook_html = (
            f'<span class="book-hook">{html.escape(copy["hook"])}</span>'
            if copy.get("hook")
            else ""
        )
        review_html = (
            f'<div class="review-box"><span class="review-label">독자 한줄평</span>'
            f'<p class="review-text">{html.escape(copy["review"])}</p></div>'
            if copy.get("review")
            else ""
        )
        rating_parts = []
        if book.get("price_origin"):
            rating_parts.append(f"정가 {book['price_origin']}")
        if book.get("score"):
            rating_parts.append(f"평점 {book['score']} {book.get('review_count', '')}".strip())
        rating_text = " · ".join(rating_parts)

        search_text = html.escape(
            f"{book['title']} {book['meta']} {book['primary_cat']} {book.get('mood', '')}"
        )

        card = f"""<article class="book-card" data-id="{pid.lower()}" data-tags="{tags_str}" {rank_attrs} data-search="{search_text}">
      <div class="book-top">
        <div class="cover-wrap"><img src="{html.escape(book['cover'])}" alt="{html.escape(book['title'])} 표지" loading="lazy"><span class="rank-badge">{first_rank}</span></div>
        <div class="info-col">
          <div class="info-head">
            <div class="badges"><span class="badge badge-cat">{html.escape(book['primary_cat'])}</span>{total_badge}{mood_badge}</div>
            <button class="wish-btn" data-wish="{pid.lower()}" aria-label="찜하기"><svg class="glyph"><use href="#glyph-heart"></use></svg></button>
          </div>
          <h2 class="book-title">{html.escape(book['title'])}</h2>
          <div class="book-meta">{html.escape(book['meta'])}</div>
          <div class="store-ranks">{pills_html}</div>
        </div>
      </div>
      <p class="book-desc">{hook_html}{html.escape(copy['desc'])}</p>
      {review_html}
      <div class="book-foot">
        <div class="price-info"><span class="price-now">{html.escape(book['price_now'])}</span><span class="price-rating">{html.escape(rating_text)}</span></div>
        <div class="btn-group"><a class="btn-link primary" href="{book['url']}" target="_blank" rel="noopener">교보문고</a></div>
      </div>
    </article>"""
        cards.append(card)

    return "\n".join(cards), len(merged)


def main() -> None:
    kst = datetime.timezone(datetime.timedelta(hours=9))
    now = datetime.datetime.now(kst)
    weekdays = ["월", "화", "수", "목", "금", "토", "일"]
    date_str = f"{now.strftime('%Y.%m.%d')} ({weekdays[now.weekday()]})"

    cache = load_cache()
    collected = scrape_kyobobook()
    cards_html, total_count = build_cards_html(collected, cache)

    if total_count < MIN_TOTAL_BOOKS:
        print(f"ERROR: Only {total_count} books collected (< {MIN_TOTAL_BOOKS}). Aborting update.")
        sys.exit(1)

    save_cache(cache)

    # 공유 미리보기(og:image)용 대표 표지: 종합 1위 → 없으면 국내소설 → 나머지 분야 첫 책
    og_image = ""
    og_order = ["total", "korean"] + [k for k, _, _ in CATEGORIES if k not in ("total", "korean")]
    for key in og_order:
        if collected.get(key) and collected[key][0].get("cover"):
            og_image = collected[key][0]["cover"]
            break

    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    out = (
        tpl.replace("{{UPDATED_DATE}}", date_str)
        .replace("{{OG_IMAGE}}", html.escape(og_image, quote=True))
        .replace("{{TOTAL_COUNT}}", str(total_count))
        .replace("{{CARDS_HTML}}", cards_html)
    )
    for key, _, _ in CATEGORIES:
        out = out.replace("{{COUNT_" + key + "}}", str(len(collected[key])))
    OUTPUT_PATH.write_text(out, encoding="utf-8")
    print(f"Generated {OUTPUT_PATH} with {total_count} books for {date_str}")


if __name__ == "__main__":
    main()
