#!/usr/bin/env python3
"""Publish official GitHub releases to LinkedIn; no third-party dependencies."""
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

PENDING = '<!-- linkedin-release:pending -->'
POSTED = re.compile(r'<!-- linkedin-release:posted(?: [^\n]*?)? -->')


def request(url, token, method='GET', payload=None, linkedin=False):
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json',
               'User-Agent': 'GitHub-Release-Publisher'}
    if linkedin:
        headers['X-Restli-Protocol-Version'] = '2.0.0'
    else:
        headers['X-GitHub-Api-Version'] = '2022-11-28'
        headers['Accept'] = 'application/vnd.github+json'
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode('utf-8')
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=30) as response:
            raw = response.read()
            return response.status, response.headers, json.loads(raw) if raw else None
    except HTTPError as exc:
        # Do not log response bodies, credentials, or headers.
        raise RuntimeError(f'{"LinkedIn" if linkedin else "GitHub"} HTTP {exc.code}') from None
    except (URLError, TimeoutError):
        raise RuntimeError(f'{"LinkedIn" if linkedin else "GitHub"} network error') from None


def format_post(project, release):
    tag = release['tag_name']
    heading = f'{project} {tag} is now available!'
    body = re.sub(r'<!--.*?-->', '', release.get('body') or '', flags=re.S)
    # Preserve release-note order and wording; remove common markdown decoration.
    body = re.sub(r'!\[[^\]]*\]\([^\n)]*\)', '', body)
    body = re.sub(r'\[([^\]]+)\]\([^\n)]*\)', r'\1', body)
    body = re.sub(r'(?m)^\s{0,3}#{1,6}\s+', '', body)
    body = re.sub(r'(?m)^\s*[-*+]\s+', '• ', body)
    body = body.replace('**', '').replace('`', '').strip()
    # Omit auto-generated full-changelog links; the actual release link follows.
    body = '\n'.join(line for line in body.splitlines()
                     if not line.strip().lower().startswith('full changelog:')).strip()
    hashtags = {'guidevault': '#DotNet #Docker #DevOps #GitHub #SoftwareDevelopment',
                'dreampause': '#SoftwareDevelopment #Gaming #GitHub #DevOps'}
    tail = f'\n\nRelease and downloads: {release["html_url"]}\n\n{hashtags.get(project.lower(), "#SoftwareDevelopment #GitHub #DevOps")}'
    prefix = heading + '\n\nRelease highlights:\n'
    if not body:
        body = 'See the release page for details.'
    budget = 2600 - len(prefix) - len(tail)
    if len(body) > budget:
        clipped = body[:max(0, budget - 1)]
        body = (clipped.rsplit('\n', 1)[0] if '\n' in clipped else clipped).rstrip() + '…'
    return prefix + body + tail


def summary(message):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a', encoding='utf-8') as output:
            output.write(message + '\n')


def main():
    repo = os.environ['GITHUB_REPOSITORY']
    token = os.environ['GH_TOKEN']
    tag = os.environ['RELEASE_TAG']
    mode = os.environ['MODE']
    base = f'https://api.github.com/repos/{repo}/releases'
    _, _, release = request(f'{base}/tags/{quote(tag, safe="")}', token)
    if release['draft'] or release['prerelease']:
        raise RuntimeError('Only published, stable releases are eligible.')
    text = format_post(repo.rsplit('/', 1)[-1], release)
    summary('## LinkedIn announcement\n\n' + '\n'.join('> ' + line for line in text.splitlines()))
    if mode == 'preview':
        summary('\nPreview only. Nothing was sent to LinkedIn.')
        print('Preview complete. See the workflow run summary.')
        return
    if mode != 'publish':
        raise RuntimeError('Invalid mode.')
    body = release.get('body') or ''
    if POSTED.search(body):
        print('Already posted; skipping.')
        return
    if PENDING in body:
        raise RuntimeError('Prior attempt is unresolved. Check LinkedIn before clearing the pending marker in the release notes.')
    access = os.environ.get('LINKEDIN_ACCESS_TOKEN', '').strip()
    author = os.environ.get('LINKEDIN_PERSON_URN', '').strip()
    if not access or not author.startswith('urn:li:person:'):
        raise RuntimeError('Missing or invalid LinkedIn secrets.')
    # Verify token and account before reserving the release for publishing.
    _, _, profile = request('https://api.linkedin.com/v2/userinfo', access, linkedin=True)
    if author != f'urn:li:person:{profile.get("sub")}' :
        raise RuntimeError('LinkedIn token and Person URN do not match.')
    release_url = f'{base}/{release["id"]}'
    request(release_url, token, 'PATCH', {'body': body + '\n\n' + PENDING})
    # No automatic retries: a timeout can occur after LinkedIn accepts a post.
    payload = {
        'author': author, 'lifecycleState': 'PUBLISHED',
        'specificContent': {'com.linkedin.ugc.ShareContent': {
            'shareCommentary': {'text': text}, 'shareMediaCategory': 'ARTICLE',
            'media': [{'status': 'READY', 'originalUrl': release['html_url'],
                       'title': {'text': f'{repo.rsplit("/", 1)[-1]} {tag}'}}]}},
        'visibility': {'com.linkedin.ugc.MemberNetworkVisibility': 'PUBLIC'}
    }
    status, headers, _ = request('https://api.linkedin.com/v2/ugcPosts', access, 'POST', payload, linkedin=True)
    if status != 201:
        raise RuntimeError('Unexpected LinkedIn response; check whether the post was published.')
    post_id = headers.get('X-RestLi-Id', '')
    marker = '<!-- linkedin-release:posted -->'
    if re.fullmatch(r'urn:li:(?:share|ugcPost):\d+', post_id):
        marker = f'<!-- linkedin-release:posted {post_id} -->'
    # Re-read to preserve any release-note edits made during the API call.
    _, _, latest = request(release_url, token)
    latest_body = latest.get('body') or ''
    updated = latest_body.replace(PENDING, marker) if PENDING in latest_body else latest_body + '\n\n' + marker
    request(release_url, token, 'PATCH', {'body': updated})
    summary('\nPublished successfully to LinkedIn.')
    print('Published successfully.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, KeyError, ValueError) as exc:
        print(f'Announcement failed: {exc}', file=sys.stderr)
        sys.exit(1)
