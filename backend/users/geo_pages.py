"""Crawler payloads for /today, /last-minute, and venue landing pages."""

from users.seo import _faq_items_json_ld, _page_breadcrumbs, _xml_attr
from users.venues_geo import VENUES


def _article(title: str, intro: str) -> str:
    return (
        '<article class="seo-crawler-snapshot">'
        f'<h1>{_xml_attr(title)}</h1><p>{_xml_attr(intro)}</p></article>'
    )


def geo_static_page(route: str, origin: str) -> dict | None:
    og_image = f'{origin}/og-share.png?v=2'
    if route == '/today':
        intro = (
            'אירועים שתאריכם היום לפי שעון ישראל. הכרטיס נשלח דיגיטלית מיד אחרי התשלום, '
            'הכסף מוחזק אצלנו ומשוחרר למוכר 36 שעות לאחר תום האירוע, '
            'בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת, ומוכרים לא משלמים עמלת פלטפורמה.'
        )
        return {
            'seo_title': 'הופעות ואירועים היום בישראל — כרטיסים זמינים | TradeTix',
            'seo_description': intro,
            'canonical_url': f'{origin}/today',
            'og_image': og_image,
            'json_ld': _faq_items_json_ld([{'question': 'אילו אירועים מופיעים היום?', 'answer': intro}]),
            'breadcrumb_json_ld': _page_breadcrumbs(route, 'הופעות היום'),
            'crawler_html': _article('הופעות ואירועים היום בישראל', intro),
        }
    if route == '/last-minute':
        intro = (
            'אירועים שההתחלה שלהם בתוך 72 השעות הקרובות. מסירה דיגיטלית מיידית, '
            'והכסף נשמר בהחזקת הכסף 36 שעות אחרי תום האירוע.'
        )
        faqs = [
            {
                'question': 'האם בטוח לקנות כרטיס דיגיטלי כמה שעות לפני ההופעה?',
                'answer': (
                    'התשלום מוחזק אצלנו עד 36 שעות אחרי תום האירוע. '
                    'אם הכרטיס לא תקין אפשר לפתוח פנייה לפני שחרור הכסף למוכר.'
                ),
            },
        ]
        return {
            'seo_title': 'כרטיסים של הדקה ה-90 — הופעות ואירועים ב-72 השעות הקרובות | TradeTix',
            'seo_description': intro,
            'canonical_url': f'{origin}/last-minute',
            'og_image': og_image,
            'json_ld': _faq_items_json_ld(faqs),
            'breadcrumb_json_ld': _page_breadcrumbs(route, 'הדקה ה-90'),
            'crawler_html': _article('כרטיסים של הדקה ה-90', intro),
        }
    if route == '/venues':
        intro = 'אינדקס אולמות עם האירועים שרשומים אליהם כרגע ב-TradeTix.'
        return {
            'seo_title': 'אולמות והיכלים בישראל — כרטיסים יד שנייה | TradeTix',
            'seo_description': intro,
            'canonical_url': f'{origin}/venues',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'ItemList',
                'itemListElement': [
                    {
                        '@type': 'ListItem',
                        'position': index,
                        'name': venue['name'],
                        'url': f'{origin}/venues/{venue["slug"]}',
                    }
                    for index, venue in enumerate(VENUES, start=1)
                ],
            },
            'breadcrumb_json_ld': _page_breadcrumbs(route, 'אולמות והיכלים'),
            'crawler_html': _article('אולמות והיכלים', intro),
        }
    if route.startswith('/venues/'):
        slug = route.split('/', 2)[-1]
        venue = next((item for item in VENUES if item['slug'] == slug), None)
        if not venue:
            return None
        intro = f'כרטיסים יד שנייה לאירועים ב{venue["name"]}.'
        return {
            'seo_title': f'כרטיסים ל{venue["name"]} | TradeTix',
            'seo_description': intro,
            'canonical_url': f'{origin}/venues/{slug}',
            'og_image': og_image,
            'json_ld': {
                '@context': 'https://schema.org',
                '@type': 'Place',
                'name': venue['name'],
                'url': f'{origin}/venues/{slug}',
                'address': {'@type': 'PostalAddress', 'addressCountry': 'IL'},
            },
            'breadcrumb_json_ld': _page_breadcrumbs(route, venue['name']),
            'crawler_html': _article(venue['name'], intro),
        }
    return None
