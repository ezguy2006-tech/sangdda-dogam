# -*- coding: utf-8 -*-
"""핫이슈 커뮤니티 글 상세 스크래퍼 (에펨코리아 포텐 / 디시 실베 / 네이트판).

trend-dashboard(5177)의 /api/hot 은 제목·추천수 같은 목록 정보만 준다. 본문·이미지·댓글은
직접 글 상세페이지를 열어야 하는데, 디시인사이드 댓글은 헤드리스 curl로는 토큰 인증에 막혀서
(2026-08-04 확인, HTTP 404) 실제 크롬(playwright channel="chrome")으로 열어 JS가 렌더링한
DOM을 그대로 읽는다. insta-cardnews의 gemini_web.py와 같은 방식.

주의: fmkorea 선택자는 이 세션에서 fmkorea가 430(과다요청 차단) 상태라 실제로 열어서
검증하지 못했다. dcbest/pann은 실제 페이지로 검증 완료.
"""
import os
import re

from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _strip_tags(html):
    text = re.sub(r"<br\s*/?>", "\n", html)
    text = re.sub(r"</p>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
            .replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'"))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _uniq(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def fetch_dcinside(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(1500)
    title = (page.title() or "").split(" - ")[0].strip()
    body_html = ""
    try:
        body_html = page.locator(".write_div").first.inner_html(timeout=5000)
    except Exception:
        pass
    images = re.findall(r'(?:data-original|src)="([^"]+dcinside[^"]+)"', body_html)
    images = _uniq(u.replace("&amp;", "&") for u in images
                    if "dcimg" in u and "loading_ori" not in u and "icon" not in u)
    body_text = _strip_tags(body_html)[:4000]

    comments = []
    try:
        items = page.locator(".cmt_list li.ub-content .usertxt").all_text_contents()
        comments = [c.strip() for c in items if c.strip()][:100]
    except Exception:
        pass
    return {"title": title, "body_text": body_text, "images": images, "comments": comments,
            "referer": "https://gall.dcinside.com/"}


def fetch_pann(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(2500)
    title = (page.title() or "").split(" |")[0].strip()
    body_html = ""
    try:
        body_html = page.locator("#contentArea").first.inner_html(timeout=5000)
    except Exception:
        pass
    images = re.findall(r'(?:data-original|data-src|src)="([^"]+)"', body_html)
    images = _uniq(u for u in images if u.startswith("http") and "icon" not in u)
    body_text = _strip_tags(body_html)[:4000]

    comments = []
    try:
        items = page.locator("dd.usertxt span").all_text_contents()
        comments = [c.strip() for c in items if c.strip()][:100]
    except Exception:
        pass
    return {"title": title, "body_text": body_text, "images": images, "comments": comments,
            "referer": "https://pann.nate.com/"}


def fetch_fmkorea(page, url):
    """2026-08-04 실제 페이지로 검증 완료 (본문 .xe_content, 댓글 .fdb_lst_ul .comment-content)."""
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(1500)
    title = (page.title() or "").split(" - ")[0].strip()
    body_html = ""
    for sel in (".xe_content", ".rd_body .xe_content", "#article_1", ".b_content"):
        try:
            body_html = page.locator(sel).first.inner_html(timeout=3000)
            if body_html:
                break
        except Exception:
            continue
    images = re.findall(r'(?:data-original|data-src|src)="([^"]+)"', body_html)
    images = [("https:" + u if u.startswith("//") else u) for u in images]
    images = _uniq(u for u in images if "image.fmkorea.com" in u and "icon" not in u and "emoticon" not in u)
    body_text = _strip_tags(body_html)[:4000]

    # ★댓글은 cpage=N으로 페이지가 나뉘고 한 페이지에 21개뿐이다. 1페이지만 읽으면 댓글
    # 500개짜리 글에서도 21개만 얻어 대본 재료가 통째로 날아간다. 5페이지까지 훑는다.
    comments = _fmkorea_comments(page, url, max_pages=5)
    return {"title": title, "body_text": body_text, "images": images, "comments": comments,
            "referer": "https://www.fmkorea.com/"}


def _fmkorea_comment_page(page):
    for sel in (".fdb_lst_ul .comment-content", ".comment_content", ".xe_content.comment_content"):
        try:
            items = page.locator(sel).all_text_contents()
            got = [c.strip() for c in items if c.strip()]
            if got:
                return got
        except Exception:
            continue
    return []


def _fmkorea_comments(page, url, max_pages=5):
    """cpage 파라미터를 갈아끼우며 댓글을 모은다. 중복이 나오면 마지막 페이지로 보고 멈춘다."""
    out = _fmkorea_comment_page(page)
    srl = re.search(r"document_srl=(\d+)", url) or re.search(r"/best/(\d+)", url)
    if not srl:
        return out[:150]
    doc = srl.group(1)
    seen = set(out)
    for cp in range(2, max_pages + 1):
        try:
            page.goto(f"https://www.fmkorea.com/index.php?document_srl={doc}&mid=best2&cpage={cp}",
                       wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
            got = _fmkorea_comment_page(page)
        except Exception:
            break
        fresh = [c for c in got if c not in seen]
        if not fresh:                      # 같은 내용이 반복되면 페이지가 끝난 것
            break
        seen.update(fresh)
        out += fresh
    return out[:150]


def fetch_naver_news(page, url):
    """네이버 뉴스 기사 (2026-08-06 실제 페이지로 검증).

    ★기사에 실린 사진은 일부러 가져오지 않는다. 언론사 보도사진을 그대로 영상 배경에 쓰면
    명백한 저작권 침해라, 뉴스 소재는 전부 AI 생성 장면으로만 채운다(images는 항상 빈 리스트).
    """
    page.goto(url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(1500)

    title = ""
    for sel in (".media_end_head_headline", "h2#title_area"):
        try:
            title = page.locator(sel).first.inner_text(timeout=3000).strip()
            if title:
                break
        except Exception:
            continue
    title = title or (page.title() or "").strip()

    body_text = ""
    for sel in ("#dic_area", "#newsct_article", "._article_content"):
        try:
            body_text = page.locator(sel).first.inner_text(timeout=3000).strip()
            if body_text:
                break
        except Exception:
            continue
    body_text = re.sub(r"\n{3,}", "\n\n", body_text)[:4000]

    # 댓글은 별도 URL에서 렌더된다 (/article/123/456 → /article/comment/123/456)
    comments = []
    m = re.search(r"/article/(\d+)/(\d+)", url)
    if m:
        try:
            page.goto(f"https://n.news.naver.com/article/comment/{m.group(1)}/{m.group(2)}",
                       wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(3000)
            items = page.locator(".u_cbox_contents").all_text_contents()
            comments = [c.strip() for c in items if c.strip()][:100]
        except Exception:
            pass

    return {"title": title, "body_text": body_text, "images": [], "comments": comments,
            "referer": "https://n.news.naver.com/"}


def fetch_youtube(page, url):
    """유튜브 영상: yt-dlp로 제목·설명을 받아 소재로 쓴다(page는 안 쓴다).

    뉴스 채널 영상은 설명란에 기사 전문이 들어있는 경우가 많아 그것만으로 대본이 나온다.
    ★영상·썸네일은 가져오지 않는다 — 남의 영상 화면을 재사용하면 저작권 침해다.
    """
    import subprocess
    ytdlp = None
    for c in (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "trend-dashboard", "yt-dlp.exe"), "yt-dlp"):
        if c == "yt-dlp" or os.path.exists(c):
            ytdlp = c
            break
    if not ytdlp:
        raise RuntimeError("yt-dlp를 찾지 못했습니다.")
    r = subprocess.run([ytdlp, "--skip-download", "--print", "%(title)s",
                        "--print", "%(channel)s", "--print", "%(description)s", url],
                       capture_output=True)
    raw = r.stdout
    for enc in ("utf-8", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise RuntimeError("yt-dlp 출력 디코딩 실패")
    lines = text.splitlines()
    if len(lines) < 3:
        raise RuntimeError(f"영상 정보를 못 읽었습니다: {r.stderr[:200]}")
    title, channel, desc = lines[0].strip(), lines[1].strip(), "\n".join(lines[2:]).strip()
    # 구독 안내·해시태그·저작권 문구 같은 상용구는 대본 재료가 아니므로 걷어낸다
    body = []
    for ln in desc.splitlines():
        s = ln.strip()
        if not s or s.startswith(("▶", "▣", "#", "ⓒ", "http")) or "구독" in s or "제보" in s:
            continue
        body.append(s)
    return {"title": title, "body_text": "\n".join(body)[:4000], "images": [],
            "comments": [], "referer": url, "channel": channel}


FETCHERS = {"news": fetch_naver_news, "dcbest": fetch_dcinside,
            "pann": fetch_pann, "fmkorea": fetch_fmkorea, "youtube": fetch_youtube}


def fetch_post(source, url, headless=True):
    return fetch_posts([(source, url)], headless=headless)[0]


def fetch_posts(pairs, headless=True):
    """(source, url) 목록을 브라우저 하나로 연달아 읽는다.

    글마다 크롬을 새로 띄우면 건당 5~8초를 그냥 버린다. 후보 미리보기처럼 여러 글을
    한 번에 볼 때 쓴다. 실패한 글은 error 키를 담은 dict로 돌려주고 나머지는 계속 진행.
    """
    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, channel="chrome")
        page = browser.new_page(user_agent=UA, viewport={"width": 1280, "height": 1600})
        try:
            for source, url in pairs:
                fn = FETCHERS.get(source)
                if not fn:
                    out.append({"url": url, "source": source, "error": f"지원하지 않는 소스: {source}",
                                "title": "", "body_text": "", "images": [], "comments": []})
                    continue
                try:
                    data = fn(page, url)
                except Exception as e:
                    data = {"error": str(e)[:200], "title": "", "body_text": "",
                            "images": [], "comments": [], "referer": ""}
                data["url"] = url
                data["source"] = source
                out.append(data)
        finally:
            browser.close()
    return out
