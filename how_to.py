"""Read-only help for the actual InstituteAxis menu; no school records are loaded."""
import re
from unicodedata import normalize

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session, url_for
from guided_videos import FEATURED, PLAYLISTS, rank_videos, written_fallback
from module_catalog import MENUS, SIDEBAR_TOOLS, SCHEMAS
from how_to_content import GUIDES, SETTINGS, UTILITY_GUIDES, TOOLS_GUIDES
from workspace_actor import private_school_owner


SEARCH_ALIASES = {
    'special-fees': 'trip fees, vacation work fee, separate receipt, bulk voucher, اضافی فیس, ٹرپ فیس, الگ رسید',
    'school-migration': 'student migration, student import, import students, unpaid fees, paid fees, opening dues, مائیگریشن, طلبہ کی منتقلی',
    'setup-institute': 'guided school setup, set up campus, school campus settings, school and campuses management, اسکول سیٹ اپ کیمپس بنائیں',
    'setup-hrm': 'human resources, staff settings, employee setup',
    'payments': 'fee collection, receive fees, payment receipt, فیس وصول فیس کی وصولی',
    'student-attendance': 'mark student attendance, طلبہ حاضری بچوں کی حاضری',
    'sms-blaster': 'send SMS, send text message, ایس ایم ایس بھیجیں پیغام بھیجیں',
    'setup-users': 'staff access, permissions, user roles',
}
SEARCH_FILLER = {'a', 'an', 'and', 'for', 'in', 'of', 'on', 'the', 'to', 'with'}


def search_terms(text):
    return re.findall(r'[^\W_]+', normalize('NFKC', text).casefold())


def search_articles(articles, query):
    terms = list(dict.fromkeys(word for word in search_terms(query) if word not in SEARCH_FILLER))
    if not query:
        return articles
    if not terms:
        return []

    ranked = []
    for article in articles:
        title = search_terms(article['title'])
        aliases = search_terms(SEARCH_ALIASES.get(article['slug'], ''))
        summary = search_terms(article['summary'])
        details = search_terms(' '.join([article['location'], *article['steps'], *article['fields'], article['note']]))
        matches = []
        for term in terms:
            weight = 0
            for words, priority in ((title, 10), (aliases, 8), (summary, 4), (details, 2)):
                if term in words:
                    weight = max(weight, priority * 2)
                elif len(term) >= 3 and any(word.startswith(term) for word in words):
                    weight = max(weight, priority)
            if weight:
                matches.append(weight)
        if matches:
            phrase = ' '.join(terms)
            bonus = 8 if any(f' {phrase} ' in f' {" ".join(words)} ' for words in (title, aliases)) else 0
            ranked.append((len(matches), sum(matches) + bonus, article))

    if not ranked:
        return []
    # Prefer every keyword when possible, then fall back to the strongest overlap.
    coverage = max(match[0] for match in ranked)
    ranked.sort(key=lambda match: match[1], reverse=True)
    return [article for count, _, article in ranked if count == coverage]


def configure_how_to(app):
    bp = Blueprint('how_to', __name__, url_prefix='/workspace/how-to')

    def catalogue():
        # Reuse the navigation resolver instead of maintaining invented links.
        menu_url = app.extensions['workspace_menu_url']
        articles = []
        identity = getattr(g, 'school_identity', None) or {}
        private_owner = (not identity.get('demo') and identity.get('scope')
                         and session.get('owner_id') and not session.get('staff_id'))
        for category, groups in {**MENUS, 'School Tools': [('', SIDEBAR_TOOLS)]}.items():
            for section, items in groups:
                for title, key in items:
                    if key.startswith('general-') and not private_owner:
                        continue
                    if key == 'lecture-timetable' and not private_school_owner():
                        continue
                    # Every menu item must have reviewed instructions. Missing
                    # content is excluded rather than replaced with filler.
                    if key not in GUIDES:
                        continue
                    summary, steps, note = GUIDES[key]
                    articles.append(dict(slug=key, category=category, title=title,
                                         location=' → '.join(filter(None, (category, section, title))),
                                         summary=summary, steps=steps, note=note,
                                         fields=[f[1] for f in SCHEMAS.get(key, [])],
                                         target=menu_url(key)))
        for slug, title, endpoint, args, summary, steps, note in SETTINGS:
            articles.append(dict(slug=slug, category='Configuration', title=title,
                                 location='Configuration → '+title, summary=summary,
                                 steps=steps, note=note, fields=[], target=url_for(endpoint, **args)))
        for slug, title, endpoint, args, summary, steps, note in UTILITY_GUIDES:
            articles.append(dict(slug=slug, category='Communication', title=title, location='Messages → '+title, summary=summary, steps=steps, note=note, fields=[], target=url_for(endpoint, **args)))
        for slug,title,endpoint,args,summary,steps,note in TOOLS_GUIDES:
            articles.append(dict(slug=slug,category='Workspace tools',title=title,location=title,summary=summary,steps=steps,note=note,fields=[],target=url_for(endpoint,**args)))
        articles.insert(0, dict(slug='dashboard', category='Dashboard', title='Dashboard & widgets',
            location='Dashboard', summary='Read school summaries and choose your dashboard widgets.',
            steps=['Open Dashboard to view the summaries available to your account.',
                   'Use General → Widgets to choose cards, change their order and review period filters.',
                   'Open a widget report to inspect the records behind its total.',
                   'Save a personal layout or set the widget dashboard as your default.'],
            note='Unavailable telemetry is labelled; a missing value is not a confirmed zero.',
            fields=[], target=url_for('ops.dashboard')))
        return articles

    @bp.get('')
    def index():
        articles = catalogue()
        categories = list(dict.fromkeys(a['category'] for a in articles))
        category = request.args.get('category', '')
        q = request.args.get('q', '').strip()[:160]
        if category and category not in categories:
            abort(404)
        filtered = search_articles([a for a in articles if not category or a['category'] == category], q)
        if request.args.get('fragment') == 'results':
            return render_template('how_to_results.html', articles=filtered, category=category, q=q)
        return render_template('how_to.html', title='Help Center', articles=filtered,
                               categories=categories, category=category, q=q,
                               counts={c:sum(a['category']==c for a in articles) for c in categories},
                               total=len(articles))

    @bp.get('/<slug>')
    def article(slug):
        if slug == 'admission-letter':
            return redirect(url_for('how_to.article', slug='certificates'))
        articles = catalogue()
        found = next((a for a in articles if a['slug'] == slug), None)
        if found is None:
            abort(404)
        return render_template('how_to_article.html', title=found['title']+' · Help Center',
                               article=found, related=[a for a in articles
                               if a['category']==found['category'] and a['slug']!=slug][:5])

    @bp.get('/videos')
    def videos():
        q = request.args.get('q', '').strip()[:160]
        matches, related = rank_videos(q)
        guide = written_fallback(q, matches)
        per_page = 24
        pages = max(1, (len(matches) + per_page - 1) // per_page)
        page = min(pages, max(1, request.args.get('page', 1, type=int)))
        offset = (page - 1) * per_page
        return render_template('guided_videos.html', title='Guided Videos', q=q,
                               playlists=PLAYLISTS, featured=FEATURED,
                               matches=matches[offset:offset + per_page], total=len(matches),
                               related=related, guide=guide, page=page, pages=pages)

    @bp.get('/videos/suggestions')
    def video_suggestions():
        q = request.args.get('q', '')[:160].lstrip()
        matches, related = rank_videos(q, live=True)
        guide = written_fallback(q, matches)
        return jsonify(
            matches=[dict(title=v.title, module=v.playlist.name, url=v.url) for v in (matches or related)[:5]],
            related=bool(related),
            guide=dict(title=guide[1], url=url_for('how_to.article', slug=guide[0])) if guide else None,
        ), 200, {'Cache-Control': 'no-store'}

    app.register_blueprint(bp)
    app.extensions['how_to_catalogue'] = catalogue
