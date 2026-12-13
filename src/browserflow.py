"""A manual, top-level verification window. No cookie export or CAPTCHA solving."""
import re
from urllib.parse import urlsplit, unquote, parse_qs
import catalog


def page_identity(url):
    """Permit localized catalog routes, not other origins or arbitrary pages."""
    if not isinstance(url,str) or len(url)>4096:
        return None
    try:
        u=urlsplit(url)
        if u.scheme!='https' or u.hostname!='driverpack.io' or u.username or u.password or u.port not in (None,443):
            return None
        route=re.fullmatch(r'/[a-z]{2}(?:-[a-z]{2})?/hwids/([^/]+)/?',u.path,re.I)
        if not route:return None
        hwid=unquote(route[1])
        if not catalog.ID_RE.fullmatch(hwid):return None
        os_values=parse_qs(u.query,keep_blank_values=True).get('os',[])
        target=os_values[0] if len(os_values)==1 and os_values[0] in catalog.OS_CHOICES else None
        return hwid.upper(),target
    except (ValueError,TypeError,AttributeError):return None


def mismatch_reason(expected,actual,raw=None):
    a,b=page_identity(expected),page_identity(actual)
    if not a or not a[1]:return 'Некоректна запитана адреса каталогу'
    if not b:return 'Відкрито іншу сторінку або інший сайт, не каталог Hardware ID'
    if a[0]!=b[0]:return 'Інший Hardware ID: очікується '+a[0]+', відкрито '+b[0]
    if a[1]!=b[1]:
        if (b[1] is None and not parse_qs(urlsplit(actual).query,keep_blank_values=True).get('os')
                and isinstance(raw,str) and len(raw.encode('utf-8'))<=8*1024*1024
                and catalog.page_metadata(raw,a[0],a[1])):
            return ''
        return 'ОС не збігається: очікується '+a[1]+', відкрито '+(b[1] or 'сторінку без вибраної ОС')+'. Виберіть потрібну Windows у каталозі.'
    return ''


def same_page(expected,actual):
    return not mismatch_reason(expected,actual)


def display_address(url):
    """Log only catalog identity, never challenge tokens or arbitrary queries."""
    v=page_identity(url)
    if v:return v[0]+' · '+(v[1] or 'ОС не вибрана')
    return 'непідтверджена адреса каталогу'


def page_status(raw, expected, actual):
    if mismatch_reason(expected,actual,raw): return 'wrong'
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>8*1024*1024:return 'invalid'
    if re.search(r'<title[^>]*>\s*(?:Just a moment|Attention Required)|/cdn-cgi/challenge-platform/|cf-chl-|challenges\.cloudflare\.com/turnstile',raw,re.I):return 'challenge'
    hwid=unquote(urlsplit(expected).path.split('/en/hwids/',1)[1].rstrip('/'))
    _,visible=catalog.parse_page(raw,hwid)
    if re.search(r'\b(?:access denied|error 1020|you have been blocked|403 forbidden)\b',visible,re.I):return 'denied'
    if hwid.casefold() in visible.casefold() or re.search(r'drivers (?:were )?not found in the catalog',visible,re.I):return 'catalog'
    return 'unknown'

def page_detail(raw, expected, actual):
    status=page_status(raw,expected,actual)
    if status!='catalog':
        return status
    hwid=unquote(urlsplit(expected).path.split('/en/hwids/',1)[1].rstrip('/'))
    _,visible=catalog.parse_page(raw,hwid)
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog',visible,re.I):
        return 'not_found'
    return 'catalog'
