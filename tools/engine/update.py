#!/usr/bin/env python3
"""Keeps the games built with another engine on the newest version of their build, the way Hermit builds them (overlay, key-2 settings, shared shader list).

  tools/engine/update.py                    which games' builds have changed since the commit game.json pins (nothing is changed)
  tools/engine/update.py --apply [--compile]   move each changed game to its build's new commit, on the dev branch:

    1. fetch the new commit into engines/ and add Hermit's front end to it (tools/engine/patch.py); pokopia-native: its setup first, and its two lines
       hermit.py build edits (the app's switches, the profile step) must still be there. Anything that no longer fits stops that game: it stays where it was.
    2. --compile: build the game's host (dmhost) with the front end, as a check (a minute or two each).
    3. game.json takes the new commit; the game's shader_list.tsv keeps its rows and names the new engine in its header (keys can change with an engine version:
       old rows a build does not have are skipped quietly, and tools/shader_list.py takes a contribution recorded with an older commit only when its shaders can be checked);
       the game's README and NOTICE.md name the new commit. One commit on dev per game; the old version's download in engines/ is deleted. Nothing is pushed.

  tools/engine/update.py --new-games        also add the Switch 2 games nxnative has a profile for and Hermit has no folder for yet (with --apply: a folder each,
                                            made from nxnative's profile: game.json, a page that links its notes, an empty shader list and reports table, a README row)
  tools/engine/update.py --ports [--issue]  also list MacNativeGames' ports (its games/<folder>) that no build here uses and tools/engine/mng_ports.tsv does not
                                            record; --issue opens one issue on this repository for each (once). Never added by itself: a port needs a build entry
  --check   only say whether anything is due (for the GitHub workflow: writes changed=true/false to $GITHUB_OUTPUT)
  --ci      on GitHub: commit on the branch checked out (main) instead of requiring dev

A game's build is: for hermit-builds, every commit; for nxnative, the commits that change its profile (dm/games/<title ID>; game.json "watch" lists other paths); for pokopia-native, every commit
of that repository. The newest such commit on the default branch (or the engine's "branch") is the one taken. Uses gh (signed in) or GitHub's public API.
"""
import base64, time, json, os, re, shutil, subprocess, sys, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINES = ROOT / 'engines'


def say(m): print(m, flush=True)


def api(path):   # GitHub REST, through GH_TOKEN/GITHUB_TOKEN or gh when signed in (higher rate limit), else anonymously
    url = f'https://api.github.com/{path}'
    hdr = {'User-Agent': 'switch2mac', 'Accept': 'application/vnd.github+json'}
    tok = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if tok:
        with urllib.request.urlopen(urllib.request.Request(url, headers=dict(hdr, Authorization=f'Bearer {tok}')), timeout=30) as f:
            return json.load(f)
    if shutil.which('gh'):
        r = subprocess.run(['gh', 'api', path], capture_output=True, text=True)
        if r.returncode == 0: return json.loads(r.stdout)
        m = re.search(r'\bHTTP (403|404|410|422)\b', r.stderr)
        if m: raise urllib.error.HTTPError(url, int(m[1]), r.stderr.strip(), None, None)
    with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=30) as f:
        return json.load(f)


def games():   # one entry a game and build (Mario Kart World has two: Hermit's engine and nxnative's), each with its engine and shader list
    out = []
    for p in sorted((ROOT / 'games').glob('*/game.json')):
        g = json.loads(p.read_text())
        bs = g.get('builds') or ([{'id': g['engine']['kind'], 'engine': g['engine'], 'shader_list': 'shader_list.tsv'}] if g.get('engine') else [])
        for b in bs:
            out.append(dict(g, **({'watch': b['watch']} if 'watch' in b else {}), **({'check': b['check']} if 'check' in b else {}),
                            engine=b['engine'], dir=p.parent, json=p, list=p.parent / b.get('shader_list', 'shader_list.tsv'),
                            name=g['name'] + (f' ({b["id"]} build)' if len(bs) > 1 else '')))
    return out


def newest(g):   # (sha, date, subject) of the newest commit of the game's build
    e = g['engine']; slug = re.search(r'github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?$', e['repo'])[1]
    paths = g.get('watch') or ([f'dm/games/{g["title_id"]}'] if e['kind'] == 'nxnative' else [''])   # switch2mac, pokopia-native: the whole repository
    best = None
    for p in paths:
        c = api(f'repos/{slug}/commits?per_page=1' + (f'&sha={e["branch"]}' if e.get('branch') else '') + (f'&path={p}' if p else ''))[0]   # engine "branch": a build that follows a branch other than the repository's default (azmasm's Ocarina of Time build: hermit-builds' ocarina branch, whose default branch is Mario Kart World's engine)
        x = (c['sha'], c['commit']['committer']['date'], c['commit']['message'].split('\n')[0])
        if not best or x[1] > best[1]: best = x
    return best


def git(*a, cwd=None, check=True):
    r = subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode: raise RuntimeError(f'git {" ".join(a[:2])}: {r.stderr.strip()}')
    return r.stdout.strip()


def fetch(repo, sha, kind):   # the engine at that commit in engines/<kind>-<sha12> (as hermit.py build fetches it)
    d = ENGINES / f'{kind}-{sha[:12]}'
    if (d / '.git').is_dir(): return d
    tmp = d.with_name(d.name + '.part'); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
    for c in (['init', '-q'], ['remote', 'add', 'origin', repo], ['fetch', '-q', '--depth', '1', 'origin', sha], ['checkout', '-q', 'FETCH_HEAD']): git('-C', str(tmp), *c)
    tmp.rename(d); return d


def py():
    v = ROOT / '.venv/bin/python'
    return str(v) if v.exists() else sys.executable


def run(cmd, env=None, cwd=None):
    r = subprocess.run([str(c) for c in cmd], env=env, cwd=cwd, capture_output=True, text=True)
    if r.returncode:   # the compiler's error lines first: its last lines are only the commands it ran, and the log keeps 1,500 characters
        out = (r.stdout + r.stderr).strip(); errors = [l for l in out.split('\n') if re.search(r'\b(error|fatal error):', l)]
        raise RuntimeError(f'{Path(str(cmd[1] if len(cmd) > 1 else cmd[0])).name}: ' + ('\n'.join(dict.fromkeys(errors)) or out)[-1500:])
    return r.stdout


def prepare(g, sha, compile_host):   # the new engine with the front end added, checked; raises on anything that does not fit
    e = g['engine']; d = fetch(e['repo'], sha, e['kind']); env = dict(os.environ)
    if e['kind'] == 'nxnative':
        say(run([py(), ROOT / 'tools/engine/patch.py', d], env=dict(env, DM_GAME=g['title_id'])).rstrip())
        if not (d / f'dm/games/{g["title_id"]}/game.tsv').is_file(): raise RuntimeError(f'the new commit has no profile for {g["title_id"]}')
        host, genv = d / 'dm/host', env
    elif e['kind'] == 'switch2mac':   # Hermit's own engine carries its front end already
        if not (d / f'dm/games/{g["title_id"]}/game.tsv').is_file(): raise RuntimeError(f'the new commit has no profile for {g["title_id"]}')
        host, genv = d / 'dm/host', env
    elif e['kind'] == 'pokopia-native':
        t = (d / 'nxs2.py').read_text()   # the two lines hermit.py build edits
        if t.count("DM_NVN_SHDUMP=shdump\\n'\n") != 1 or t.count("'shader_facts.seed.tsv'):") != 1: raise RuntimeError('nxs2.py changed where hermit.py build edits it (APP_ENV, the profile step)')
        nx = d / 'nxnative'; env = dict(env, NXNATIVE=str(nx))
        run([py(), d / 'nxs2.py', 'setup', '--no-ios'], env=env, cwd=d)
        say(run([py(), ROOT / 'tools/engine/patch.py', nx]).rstrip())
        host = nx / 'dm/host'; prof = d / 'profile'
        genv = dict(env, DM_GAMES_DIR=str(prof), DM_GAMES_FIRST='1', DM_GAME=g['title_id'])
    elif e['kind'] == 'macnativegames':   # its own runtime and builder (build_app.py), no Hermit front end: the new commit must still have the builder and the game's runtime
        b = e.get('builder') or {}
        if b.get('steps'):   # a port built in steps (Xenoblade 3): its scripts and its Makefile's targets must still be there
            cwd = b.get('cwd', ''); files = [f'{cwd}/Makefile']; targets = set()
            for s in b['steps']:
                if s['cmd'][0] == 'make': targets |= {x for x in s['cmd'][1:] if '=' not in x}
                files += [f'{cwd}/{x}' for x in s['cmd'] if x.endswith('.py') and '{' not in x]
        else: files = [b['script']] if b else list(dict.fromkeys(['build_app.py'] + [p for p in g.get('watch', ['games/totk']) if p and p != 'build_app.py']))   # a community port: its own builder script
        for f in dict.fromkeys(files):
            if not (d / f).exists(): raise RuntimeError(f'the new commit has no {f}')
        if b.get('steps'):
            mk = (d / b.get('cwd', '') / 'Makefile').read_text()
            gone = sorted(t for t in targets if not re.search(rf'^{re.escape(t)}\s*:', mk, re.M))
            if gone: raise RuntimeError(f'the new commit\'s {b.get("cwd", "")}/Makefile has no target {", ".join(gone)}')
        return
    else: raise RuntimeError(f'engine kind {e["kind"]} unknown')
    if compile_host:
        v = subprocess.run(['sw_vers', '-productVersion'], capture_output=True, text=True).stdout.strip().split('.')
        run(['make', '-C', host, f'GAME={g["title_id"]}', f'MACOS_MIN={v[0]}.{v[1] if len(v) > 1 else 0}', 'dmhost'], env=genv)
        (host / 'dmhost').unlink(missing_ok=True)
        say('  host compiles with the overlay, key-2 settings and the shared shader list')


def bump(g, sha):   # the repository's files name the new commit
    old = g['engine']['commit']; kind = g['engine']['kind']
    j = g['json']; j.write_text(j.read_text().replace(old, sha))
    sl = g['list']
    if sl.exists():
        lines = sl.read_text().split('\n')
        for i in range(min(5, len(lines))):
            if lines[i].startswith('#'): lines[i] = lines[i].replace(f'{kind}-{old[:12]}', f'{kind}-{sha[:12]}').replace(f'at {old[:12]}', f'at {sha[:12]}')
        sl.write_text('\n'.join(lines))
    rd = g['dir'] / 'README.md'
    if rd.exists(): rd.write_text(rd.read_text().replace(old, sha))
    n = ROOT / 'NOTICE.md'; t = n.read_text().split('\n')
    for i, l in enumerate(t):
        if g['engine']['repo'] in l or f'games/{g["dir"].name}/' in l:
            for k in (12, 8, 7): l = l.replace(f'`{old[:k]}`', f'`{sha[:k]}`')
            t[i] = l
    n.write_text('\n'.join(t))


NX_REPO = 'https://github.com/seedds/nxnative'


def slug(name):   # a folder name: letters and digits, accents dropped ("Pokémon" → pokemon), words joined by -
    import unicodedata
    return re.sub(r'[^a-z0-9]+', '-', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()).strip('-')


def _nx_game_info(tid):   # (title ID, name, version, newest commit sha, commit subject) from nxnative's dm/games/<tid>
    tsv = base64.b64decode(api(f'repos/seedds/nxnative/contents/dm/games/{tid}/game.tsv?ref=main')['content']).decode('utf-8', 'replace')
    name = next((l.split('\t', 1)[1].strip() for l in tsv.splitlines() if l.startswith('name\t')), tid)
    build = next((l.split('\t') for l in tsv.splitlines() if l.startswith('build\t')), ['build', 'v0'])
    c = api(f'repos/seedds/nxnative/commits?per_page=1&path=dm/games/{tid}')[0]
    return (tid, name, build[1] if tid.startswith('04') else versions_of(tsv), c['sha'], c['commit']['message'].split('\n')[0])


def new_games(check=False):   # [(title ID, name, version, newest commit of its profile)]: nxnative's Switch 2 and Switch profiles Hermit has no folder for
    have = {g['title_id'] for g in games()} | {json.loads(p.read_text())['title_id'] for p in (ROOT / 'games').glob('*/game.json')}
    dm = api('repos/seedds/nxnative/contents/dm?ref=main')
    games_sha = next((x['sha'] for x in dm if x['name'] == 'games'), None)
    tree = api(f'repos/seedds/nxnative/git/trees/{games_sha}?recursive=1') if games_sha else {'truncated': True}
    if not tree.get('truncated'):
        tids = sorted(x['path'].split('/')[0] for x in tree['tree']
                      if x['type'] == 'blob' and x['path'].endswith('/game.tsv') and x['path'].count('/') == 1
                      and re.fullmatch(r'0[14][0-9A-F]{14}', x['path'].split('/')[0]) and x['path'].split('/')[0] not in have)
    else:   # fallback if the tree ever truncates
        tids = []
        for item in api('repos/seedds/nxnative/contents/dm/games?ref=main'):
            tid = item['name']
            if item['type'] == 'dir' and re.fullmatch(r'0[14][0-9A-F]{14}', tid) and tid not in have:
                tids.append(tid)
    if check: return [(tid, tid, '', '', '') for tid in tids]
    def iter_games():
        for tid in tids:
            try: yield _nx_game_info(tid)
            except urllib.error.HTTPError as x:
                if x.code == 404: say(f'new games: {tid} in nxnative has no game.tsv yet, skipped')
                else: say(f'new games: {tid} skipped ({x})')
            except Exception as x:
                say(f'new games: {tid} skipped ({x})')
    return iter_games()


MNG_REPO = 'ly05010419/MacNativeGames'
MNG_PORTS = ROOT / 'tools/engine/mng_ports.tsv'


def mng_ports():   # [(folder, name, title ID or '')]: MacNativeGames' ports (its games/<folder>) that no Hermit build uses and mng_ports.tsv does not record
    """A port is used when a macnativegames build's "watch", builder script or cwd names its folder. mng_ports.tsv records the others, each with why
    it is not a build yet, so only a port MacNativeGames adds later is reported. Its name and title ID come from the port's own game.json
    (MacNativeGames' manifest, schema 1) when it has one, else from its README (the first heading, the first title ID in it)."""
    import base64, urllib.error
    used = set()
    for g in games():
        e = g['engine']
        if e['kind'] != 'macnativegames': continue
        for p in list(g.get('watch', [])) + [e.get('builder', {}).get('script', ''), e.get('builder', {}).get('cwd', '')]:
            m = re.match(r'games/([^/]+)', p or '')
            if m: used.add(m[1])
    known = {l.split('\t')[0] for l in MNG_PORTS.read_text(encoding='utf-8').splitlines() if l and not l.startswith('#')} if MNG_PORTS.is_file() else set()
    out = []
    for item in api(f'repos/{MNG_REPO}/contents/games'):
        x = item['name']
        if item['type'] != 'dir' or x in used or x in known: continue
        name, tid = x, ''
        for f in ('game.json', 'README.md'):
            try: t = base64.b64decode(api(f'repos/{MNG_REPO}/contents/games/{x}/{f}')['content']).decode('utf-8', 'replace')
            except urllib.error.HTTPError as err:
                if err.code != 404: raise
                continue
            if f == 'game.json':
                try: j = json.loads(t); name, tid = j.get('name') or name, (j.get('title_id') or '').upper()
                except ValueError: pass
            else:
                h = next((l.lstrip('# ').strip() for l in t.splitlines() if l.startswith('# ')), '')
                if name == x and h: name = h
                if not tid: tid = (re.search(r'\b(0[14][0-9A-Fa-f]{14})\b', t) or [None, ''])[1].upper()
            if tid and name != x: break
        out.append((x, name.split(' — ')[0].strip() or x, tid))   # "Mario Kart 8 Deluxe — native macOS target": the game's name
    return out


def report_port(folder, name, tid):   # one issue on this repository per new port (never twice: an issue of any state whose title names the folder stops it)
    repo = os.environ.get('GITHUB_REPOSITORY', 'azmasm/hermit')
    title = f'New MacNativeGames port: {name} (games/{folder})'
    r = subprocess.run(['gh', 'issue', 'list', '--repo', repo, '--state', 'all', '--search', f'"games/{folder}" in:title', '--json', 'title'], capture_output=True, text=True)
    if r.returncode != 0: say(f'  could not look for an issue about it ({r.stderr.strip()[:120]})'); return
    if any(f'(games/{folder})' in i['title'] for i in json.loads(r.stdout or '[]')): say('  already reported'); return
    have = next((p.parent.name for p in (ROOT / 'games').glob('*/game.json') if tid and json.loads(p.read_text())['title_id'].upper() == tid), None)
    body = (f'MacNativeGames has a port Hermit has no build for: [games/{folder}](https://github.com/{MNG_REPO}/tree/main/games/{folder})'
            + (f', title ID `{tid}`' if tid else '') + '.\n\n'
            + (f'Hermit already has this game ([games/{have}](https://github.com/{repo}/tree/main/games/{have})), so it would be a further build there.' if have else 'Hermit has no folder for this game yet.')
            + '\n\nTo add it: a `macnativegames` build in that game\'s `game.json` that runs the port\'s builder as its README says (see the other MacNativeGames builds), '
            + 'then close this issue. Not adding it: a line in `tools/engine/mng_ports.tsv` with why, then close this issue.\n\n'
            + '_Opened by `tools/engine/update.py --ports` (the Update builds workflow)._')
    r = subprocess.run(['gh', 'issue', 'create', '--repo', repo, '--title', title, '--body', body], capture_output=True, text=True)
    say(f'  reported: {r.stdout.strip()}' if r.returncode == 0 else f'  could not open an issue ({r.stderr.strip()[:120]})')


def add_game(tid, name, version, sha):
    """A game nxnative has a profile for, as a folder like Donkey Kong Bananza's: game.json, a page pointing at nxnative's notes (nothing is
    copied from them), an empty shared shader list and reports table, and its rows in the README's two tables."""
    d = ROOT / 'games' / slug(name); d.mkdir(parents=True, exist_ok=True)
    ver = f'update {version}' if version not in ('v0', '') else 'base game'
    upd = f'`base/` and `updates/{version[1:]}/`' if version[1:].isdigit() and version != 'v0' else '`base/` (exefs and romfs)'
    (d / 'game.json').write_text(json.dumps({'title_id': tid, 'name': name, 'version': ver, 'engine': {'kind': 'nxnative', 'repo': NX_REPO, 'commit': sha}, 'disk_gb': 50}, indent=1, ensure_ascii=False) + '\n')
    (d / 'shader_list.tsv').write_text(f'# switch2mac shared shader list\tgame={tid}\tengine=nxnative-{sha[:12]}\n# {name}, built with nxnative at {sha[:12]}. Added to nxnative\'s own seed list '
                                       '(its profile\'s pso_manifest.tsv) at build time; shipped in the app as pso_manifest.tsv.\n# Rows: S<TAB>shader key<TAB>stage / C<TAB>compute shader key / '
                                       'R<TAB>render pipeline key (hex): identifiers and render state only, no game data. Row order = first-use order; do not sort.\n')
    (d / 'reports.tsv').write_text(f"# How {name} ran on players' Macs, by build. Only reports that name the Mac are kept.\n"
                                   '# Columns: Mac, chip, memory (GB), macOS, build (game.json build id, with its commit when known), fps, peak memory (GB), notes, source, date (when known; tools/reports.py adds it)\n')
    notes = f'{NX_REPO}/tree/{sha}/dm/games/{tid}'
    (d / 'README.md').write_text(f"""# {name}

Title ID `{tid}`, {ver}. Added automatically when [nxnative]({NX_REPO}) added its profile: see [nxnative's notes on it]({notes}) for how far it plays and on which Mac.

Built with nxnative's own builder at the commit `game.json` names (fetched once into `./engines`), with Hermit's front end added (`tools/engine/patch.py`): the game starts at once, **key 1** is the performance overlay and **key 2** the settings.

| What | |
|---|---|
| Profile and notes | [nxnative `dm/games/{tid}`]({notes}) |
| Dump folder | {upd} |

## Shared shader list

[`shader_list.tsv`](shader_list.tsv): this game's own list of shaders and pipelines players have met, for this engine version only. It starts empty: when you close the game, the app offers to send what it built.

## How it runs on players' Macs

[`reports.tsv`](reports.tsv): every report that names the Mac. Tell others how it ran with the [How it ran](https://github.com/azmasm/hermit/issues/new?template=how-it-ran.yml) form.

## Build

In the Hermit app: choose your dump folder on the **Builds** page and press **Build**. In Terminal:

```bash
./hermit.py build "<your dump folder>"
```
""")
    r = ROOT / 'README.md'; t = r.read_text()
    row = f"| {name} | {ver} | [nxnative]({NX_REPO}) | Added from nxnative's profile: see [its notes]({notes}). | [games/{slug(name)}](games/{slug(name)}) |\n"
    t = t.replace('| Your game? |', row + '| Your game? |', 1)
    lines = t.split('\n'); i = next(k for k, l in enumerate(lines) if l.startswith('| Game | The folder you choose holds |'))
    j = i + 2
    while j < len(lines) and lines[j].startswith('|'): j += 1
    lines.insert(j, f'| {name} | {upd} |')
    r.write_text('\n'.join(lines))
    return d


def versions_of(tsv):   # a Switch profile's versions: [(version id, display version)] from its "build" lines ("build  v262144  1.2.2  main=..."), in order
    return [(l.split('\t')[1], l.split('\t')[2] if len(l.split('\t')) > 2 else '') for l in tsv.splitlines() if l.startswith('build\t')]


def add_switch1_game(tid, name, versions, sha):
    """A Switch game nxnative has a profile for: game.json (checked once a day: Switch games are many and their profiles move rarely), a page pointing at nxnative's
    notes (nothing copied from them), an empty shared shader list and reports table. Built from the player's own .nsp / .xci with their own prod.keys"""
    d = ROOT / 'games' / slug(name)
    if d.exists(): d = ROOT / 'games' / f'{slug(name)}-{tid.lower()}'
    d.mkdir(parents=True)
    shown = ', '.join(v or vid for vid, v in versions) or 'see its profile'
    (d / 'game.json').write_text(json.dumps({'title_id': tid, 'name': name, 'version': shown, 'console': 'switch', 'check': 'daily',
        'builds': [{'id': 'nxnative', 'name': 'nxnative', 'versions': [vid for vid, _ in versions], 'version_names': {vid: v for vid, v in versions if re.fullmatch(r'\d+(\.\d+)+', v or '')}, 'engine': {'kind': 'nxnative', 'repo': NX_REPO, 'commit': sha},
                    'shader_list': 'shader_list.tsv', 'about': f"nxnative's profile ({shown}) with Hermit's overlay and key-2 settings: see its notes for how far it plays."}],
        'disk_gb': 30}, indent=1, ensure_ascii=False) + '\n')
    (d / 'shader_list.tsv').write_text(f'# switch2mac shared shader list\tgame={tid}\tengine=nxnative-{sha[:12]}\n# {name}, built with nxnative at {sha[:12]}. Added to nxnative\'s own seed list '
                                       '(its profile\'s pso_manifest.tsv) at build time.\n# Rows: S<TAB>shader key<TAB>stage / C<TAB>compute shader key / '
                                       'R<TAB>render pipeline key (hex): identifiers and render state only, no game data. Row order = first-use order; do not sort.\n')
    (d / 'reports.tsv').write_text(f"# How {name} ran on players' Macs, by build. Only reports that name the Mac are kept.\n"
                                   '# Columns: Mac, chip, memory (GB), macOS, build (game.json build id, with its commit when known), fps, peak memory (GB), notes, source, date (when known; tools/reports.py adds it)\n')
    notes = f'{NX_REPO}/tree/{sha}/dm/games/{tid}'
    (d / 'README.md').write_text(f"""# {name}

Title ID `{tid}`. A **Switch** game: built from your own copy's `.xci` / `.nsp` files with your own `prod.keys` (see [LEGAL.md](../../LEGAL.md)). Versions: {shown}.

Added automatically from [nxnative]({NX_REPO})'s profile: see [its notes]({notes}) for how far it plays and on which Mac. Built with nxnative's builder at the commit `game.json` names, with Hermit's front end: the game starts at once, **key 1** is the performance overlay and **key 2** the settings.

## Shared shader list

[`shader_list.tsv`](shader_list.tsv): shaders and pipelines players have met. When you close the game, the app offers to send what it built.

## How it runs on players' Macs

[`reports.tsv`](reports.tsv): every report that names the Mac. Tell others how it ran with the [How it ran](https://github.com/azmasm/hermit/issues/new?template=how-it-ran.yml) form.

## Build

In the Hermit app: **+ Build game**, choose the game's file (or the folder with its base game, update and DLC), then your `prod.keys`. In Terminal:

```bash
./hermit.py build "<the game's .xci or .nsp, or its folder>" --keys <path of prod.keys>
```
""")
    return d


def main():
    if '-h' in sys.argv or '--help' in sys.argv: print(__doc__); return
    apply_, compile_host, ci, check = '--apply' in sys.argv, '--compile' in sys.argv, '--ci' in sys.argv, '--check' in sys.argv
    if apply_ and not ci and git('-C', str(ROOT), 'branch', '--show-current') != 'dev': sys.exit('--apply works on the dev branch only (git switch dev; the first time: git switch -c dev main)')
    if apply_ and git('-C', str(ROOT), 'status', '--porcelain', '--untracked-files=no'): sys.exit('--apply needs a clean branch: commit or put away the changes first')
    if check: apply_ = False
    sign = '' if ci else '\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n'   # a commit made on GitHub is the workflow's own
    changed = 0
    hour = time.gmtime().tm_hour
    for g in games():
        e = g['engine']
        if g.get('check') == 'never': continue
        if g.get('check') == 'daily' and os.environ.get('GITHUB_ACTIONS') and int(g['title_id'][2:12], 16) % 24 != hour: continue   # checked in its own hour of the day on GitHub (the rate limit), every run here
        try: sha, date, subj = newest(g)
        except Exception as x: say(f'{g["name"]}: could not check {e["repo"]} ({x})'); continue
        if sha == e['commit']: say(f'{g["name"]}: up to date ({e["kind"]} {sha[:12]})'); continue
        changed += 1
        say(f'{g["name"]}: {e["kind"]} has a newer build: {sha[:12]} ({date[:10]}: {subj}); pinned {e["commit"][:12]}')
        if not apply_: continue
        try:
            prepare(g, sha, compile_host)
        except RuntimeError as x:
            say(f'  NOT updated: {x}'); continue
        bump(g, sha)
        old = ENGINES / f'{e["kind"]}-{e["commit"][:12]}'   # the replaced version's download (hundreds of MB): no game pins it any more
        if old.is_dir() and not any(x['engine']['commit'][:12] == e['commit'][:12] for x in games() if x['engine']['kind'] == e['kind']): shutil.rmtree(old)
        git('-C', str(ROOT), 'add', '-A', 'games', 'NOTICE.md')
        msg = f'{g["name"]}: {e["kind"]} {sha[:12]} ({subj})\n\nThe build moved from {e["commit"][:12]}; Hermit\'s overlay, key-2 settings and shared shader list re-applied (tools/engine/update.py).\n{sign}'
        subprocess.run(['git', '-C', str(ROOT), 'commit', '-q', '-m', msg], env=dict(os.environ, TZ='UTC'), check=True)
        say(f'  updated: {git("-C", str(ROOT), "log", "--oneline", "-1")}')
    if '--new-games' in sys.argv:
        try: found = new_games(check=check)
        except Exception as x: say(f'new games: could not check nxnative ({x})'); found = []
        if check:
            if found:
                changed += len(found)
                say(f'new games in nxnative: {len(found)} ({", ".join(tid for tid, *_ in found[:10])}{", ..." if len(found) > 10 else ""})')
        else:
            for tid, name, version, sha, subj in found:
                changed += 1; say(f'new game in nxnative: {name} ({tid}, {version}) at {sha[:12]} ({subj})')
                if not apply_: continue
                g = {'name': name, 'title_id': tid, 'engine': {'kind': 'nxnative', 'repo': NX_REPO, 'commit': sha}}
                try: prepare(g, sha, compile_host)
                except RuntimeError as x: say(f'  NOT added: {x}'); continue
                d = add_switch1_game(tid, name, version, sha) if tid.startswith('01') else add_game(tid, name, version, sha)
                git('-C', str(ROOT), 'add', '-A', str(d), 'README.md')
                subprocess.run(['git', '-C', str(ROOT), 'commit', '-q', '-m', f'New game: {name} (nxnative {sha[:12]})\n\nnxnative added its profile ({subj}); Hermit builds it with nxnative\'s builder and its front end (tools/engine/update.py --new-games).\n{sign}'],
                               env=dict(os.environ, TZ='UTC'), check=True)
                say(f'  added: {git("-C", str(ROOT), "log", "--oneline", "-1")}')
    if '--ports' in sys.argv:   # reported, never added by itself: each port needs a build entry made from its README (and does not set changed: the Mac job has nothing to do for it)
        try: ports = mng_ports()
        except Exception as x: say(f'new ports: could not check MacNativeGames ({x})'); ports = []
        for folder, name, tid in ports:
            say(f'new port in MacNativeGames: {name} (games/{folder}' + (f', {tid}' if tid else '') + '): no build here yet, and tools/engine/mng_ports.tsv does not record it')
            if '--issue' in sys.argv: report_port(folder, name, tid)
        if not ports: say('new ports: none (every MacNativeGames port is a build here or recorded in tools/engine/mng_ports.tsv)')
    if not changed: say('all builds up to date, no new games')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f: f.write(f'changed={"true" if changed else "false"}\n')


if __name__ == '__main__':
    main()
