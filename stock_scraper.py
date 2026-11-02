# -*- coding: utf-8 -*-
"""펨코 주식 게시판 소재 수집 (상따도감 채널용).

★목록 경로를 찾는 데 시행착오가 있었으므로 결론만 남긴다 (2026-08-12 실측):
  - 최신순(/stock)은 못 쓴다. 회전이 극단적으로 빨라 5페이지(100건)가 겨우 8분치라
    조회 2·댓글 0짜리 갓 올라온 글만 나온다.
  - sort_index=voted_count 는 전체 기간 명예의전당(2019~2021년 글)이 나온다.
  - sort_index=comment_count 는 아예 먹지 않는다(최신순 그대로).
  - 정답은 게시판 안의 "인기" 탭 = sort_index=pop&order_type=desc.
    6페이지 = 120건 = 하루치가 통째로 커버되고, 마크업이 best2와 동일한 li_best2라
    trend-dashboard의 hotFmkorea 파서를 거의 그대로 재활용할 수 있다.
    덤으로 잡담·질문 카테고리가 빠져서 노이즈 필터가 공짜로 딸려온다.

댓글은 hotissue_scraper와 같은 이유로 실제 크롬(playwright channel="chrome")으로 읽는다.
단 cpage 페이징 URL의 mid를 best2가 아니라 stock으로 줘야 한다.
"""
import re

from playwright.sync_api import sync_playwright

LIST_URL = ("https://www.fmkorea.com/index.php?mid=stock"
            "&sort_index=pop&order_type=desc&page={}")
POST_URL = "https://www.fmkorea.com/index.php?mid=stock&document_srl={}"

# 인기 탭에 올라오는 카테고리. 잡담/질문은 애초에 인기 탭에 안 뜨지만, 혹시 올라와도
# 대본 재료가 없으므로 제외한다.
GOOD_CATS = {"국내주식", "해외주식", "정보공유", "실적발표", "종목추천,분석"}

_ITEM = re.compile(r'<li class="li\s+li_best2.*?</li>', re.S)


def _unesc(s):
    return (s or "").replace("&amp;", "&").replace("&quot;", '"') \
                    .replace("&#039;", "'").replace("&nbsp;", " ") \
                    .replace("&lt;", "<").replace("&gt;", ">")


def _strip(html):
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S)
    html = re.sub(r"<br\s*/?>", "\n", html)
    html = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"[ \t]+", " ", _unesc(html)).strip()


def parse_list(html):
    """인기 탭 목록 HTML에서 글 정보를 뽑는다."""
    out = []
    for blk in _ITEM.findall(html):
        m = re.search(r'<span class="ellipsis-target">(.*?)</span>', blk, re.S) \
            or re.search(r'data-original-title="([^"]*)"', blk)
        srl = re.search(r"document_srl=(\d+)", blk)
        if not m or not srl:
            continue
        title = _unesc(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        if not title:
            continue
        cm = re.search(r'<span class="comment_count">\[(\d+)\]</span>', blk)
        vt = re.search(r'pc_voted_count[^"]*"[^>]*>.*?<span class="count">(-?\d+)</span>', blk, re.S)
        cat = re.search(r'<span class="category">\s*<a[^>]*>([^<]*)</a>', blk, re.S)
        rd = re.search(r'<span class="regdate">\s*([^<\s][^<]*?)\s*<', blk, re.S)
        out.append({
            "source": "stock",
            "title": title,
            "url": POST_URL.format(srl.group(1)),
            "srl": srl.group(1),
            "comments": int(cm.group(1)) if cm else 0,
            "votes": int(vt.group(1)) if vt else 0,
            "cat": _unesc(cat.group(1)).strip() if cat else "",
            "when": _unesc(rd.group(1)).strip() if rd else "",
        })
    return out


def list_hot(pages=6, headless=True):
    """인기 탭에서 하루치 후보 목록을 모은다 (중복 제거)."""
    rows, seen = [], set()
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=headless)
        page = b.new_page()
        for i in range(1, pages + 1):
            try:
                page.goto(LIST_URL.format(i), wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1200)
                got = parse_list(page.content())
            except Exception:
                continue
            fresh = [g for g in got if g["url"] not in seen]
            if not fresh:                     # 같은 목록이 반복되면 끝
                break
            seen.update(g["url"] for g in fresh)
            rows += fresh
        b.close()
    return rows


def _comments_on_page(page):
    for sel in (".fdb_lst_ul .comment-content", ".comment_content", ".xe_content.comment_content"):
        try:
            got = [c.strip() for c in page.locator(sel).all_text_contents() if c.strip()]
            if got:
                return got
        except Exception:
            continue
    return []


def _comments(page, srl, max_pages=5):
    """cpage를 갈아끼우며 댓글을 모은다. 한 페이지에 21개뿐이라 1페이지만 읽으면 재료가 날아간다."""
    out = _comments_on_page(page)
    seen = set(out)
    for cp in range(2, max_pages + 1):
        try:
            page.goto(f"https://www.fmkorea.com/index.php?mid=stock&document_srl={srl}&cpage={cp}",
                      wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
            got = _comments_on_page(page)
        except Exception:
            break
        fresh = [c for c in got if c not in seen]
        if not fresh:
            break
        seen.update(fresh)
        out += fresh
    return out[:150]


def fetch_posts(items, headless=True, max_comment_pages=5):
    """후보 목록(list_hot 결과)의 본문·이미지·댓글을 브라우저 하나로 연속 수집한다."""
    results = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=headless)
        page = b.new_page()
        for it in items:
            rec = dict(it)
            rec.update({"body_text": "", "images": [], "comments": [],
                        "referer": "https://www.fmkorea.com/"})
            try:
                page.goto(it["url"], wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1500)
                body_html = ""
                for sel in (".xe_content", ".rd_body .xe_content", "#article_1", ".b_content"):
                    try:
                        body_html = page.locator(sel).first.inner_html(timeout=2500)
                        if body_html:
                            break
                    except Exception:
                        continue
                imgs = re.findall(r'(?:data-original|data-src|src)="([^"]+)"', body_html or "")
                imgs = [("https:" + u if u.startswith("//") else u) for u in imgs]
                rec["images"] = [u for u in dict.fromkeys(imgs)
                                 if "image.fmkorea.com" in u and "icon" not in u and "emoticon" not in u]
                rec["body_text"] = _strip(body_html)[:4000]
                rec["comments"] = _comments(page, it["srl"], max_comment_pages)
            except Exception as e:
                rec["error"] = str(e)[:200]
            results.append(rec)
        b.close()
    return results


def rank(rows, by="comments", min_comments=0, min_votes=0, exclude_urls=()):
    """후보를 정렬한다. by='comments'(관심도) 또는 'votes'(호응도)."""
    ex = set(exclude_urls)
    cand = [r for r in rows
            if r["url"] not in ex
            and (not GOOD_CATS or r["cat"] in GOOD_CATS)
            and r["comments"] >= min_comments
            and r["votes"] >= min_votes]
    key = (lambda r: (r["comments"], r["votes"])) if by == "comments" else (lambda r: (r["votes"], r["comments"]))
    return sorted(cand, key=key, reverse=True)


if __name__ == "__main__":
    import argparse
    import io
    import sys

    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=6)
    ap.add_argument("--by", choices=["comments", "votes"], default="comments")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    rows = list_hot(a.pages)
    times = [r["when"] for r in rows if r["when"]]
    print(f"수집 {len(rows)}건  시간대 {min(times)} ~ {max(times)}" if times else f"수집 {len(rows)}건")
    cats = {}
    for r in rows:
        cats[r["cat"]] = cats.get(r["cat"], 0) + 1
    print("카테고리:", cats)
    print(f"\n--- {a.by} 기준 TOP {a.top}")
    for r in rank(rows, by=a.by)[:a.top]:
        print(f"  댓{r['comments']:>4} 추{r['votes']:>4} [{r['when']:>6}] ({r['cat']}) {r['title'][:44]}")
