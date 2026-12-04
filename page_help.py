"""Resolve inline guidance from the rendered screen or an existing Help Center article."""
from functools import lru_cache
from urllib.parse import parse_qsl, urlsplit

from flask import before_render_template, request

from page_help_content import PAGES


@lru_cache(maxsize=256)
def local_route(target):
    parts = urlsplit(target)
    return parts.path, tuple(parse_qsl(parts.query))


def configure_page_help(app):
    @before_render_template.connect_via(app)
    def provide_help(sender, template, context, **kwargs):
        name = template.name or ''
        if not name.endswith('.html'):
            return
        page = name.removesuffix('.html')
        variant = context.get('pview') or context.get('view') or context.get('step')
        help_topic = PAGES.get(f'{page}:{variant}') or PAGES.get(page)
        article = None
        workspace = request.path.startswith(('/workspace/', '/records/'))
        if workspace and (help_topic is None or page in {'fees', 'reports', 'attendance_report', 'school_settings', 'payroll'}):
            # Filter arguments (dates, pagination, search) need no separate guide.
            # Route selectors such as report view and module do.
            matches = []
            for entry in app.extensions['how_to_catalogue']():
                if page == 'register' and entry['slug'] == context.get('kind'):
                    matches.append((100, entry))
                    continue
                path, query = local_route(entry['target'])
                if request.path == path and all(request.args.get(key) == value for key, value in query):
                    matches.append((len(query), entry))
            if matches:
                article = max(matches, key=lambda match: match[0])[1]
                help_topic = article['summary'], article['steps'], article['note']
        if help_topic is None and page == 'register':
            help_topic = (
                'Use this register to enter and review school records.',
                ['Filter by campus or status and open an existing record to inspect it.',
                 'For a new entry, fill in the required fields and save. Check the campus and person before submitting.',
                 'Review the saved status before approving, posting or archiving an entry.'],
                '',
            )
        if help_topic is None:
            topic = context.get('title') or page.replace('_', ' ').title()
            help_topic = (
                f'Use the options available on {topic}.',
                ['Check the school, campus, person and date displayed before proceeding.',
                 'If this page lists records, use the available filters and open the relevant item. If this page saves changes, complete the required fields and review the selection first.',
                 'After saving, look for a confirmation and reopen the original record to verify it. Use the Help Center for instructions by module.'],
                '',
            )
        context['page_help'] = dict(summary=help_topic[0], steps=help_topic[1], note=help_topic[2],
                                    article=article, workspace=workspace)
