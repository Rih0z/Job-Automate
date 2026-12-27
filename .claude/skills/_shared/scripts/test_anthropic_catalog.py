import json
from pathlib import Path
import subprocess
import sys
import tempfile

shared = Path('.claude/skills/_shared')
source = shared / 'anthropic-best-practices.json'
old = json.loads(source.read_text(encoding='utf-8'))
script = shared / 'scripts/anthropic_catalog.py'
def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
with tempfile.TemporaryDirectory() as temporary:
    base = Path(temporary)
    catalog = base / 'catalog'
    catalog.mkdir()
    kinds = {}
    order = []
    for item in old['principles']:
        identifier = item['id']
        order.append(identifier)
        kind = 'skills' if item['category'] == 'authoring' else item['category']
        kinds.setdefault(kind, []).append(identifier)
        attribution = old['sources'][item['source']]
        write(catalog / (identifier + '.json'), {**item, 'source_url': attribution['url'], 'fetched': attribution['fetched'], 'applies_to': ['fixture'], 'normativity': 'unverified'})
    kinds.update(agents=kinds['subagents'], commands=kinds['skills'])
    index = {'legacy': {k: v for k, v in old.items() if k != 'principles'}, 'order': order, 'by_kind': kinds}
    write(catalog / 'index.json', index)
    def run(*args, expected=0):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        process = subprocess.run([sys.executable, "-S", str(script), str(catalog), *map(str, args)], capture_output=True, text=True)
        assert process.returncode == expected, process.stderr
        return process
    run('--check', source)
    run('--render', base / 'a.json')
    run('--render', base / 'b.json')
    assert (base / 'a.json').read_bytes() == (base / 'b.json').read_bytes()
    paths = run('--resolve', '--kind', 'skills', '--id', kinds['rules'][0]).stdout.splitlines()
    assert len(paths) == len(kinds['skills']) + 1
    assert all(Path(path).is_absolute() for path in paths)
    assert run('--resolve', '--kind', 'commands').stdout == run('--resolve', '--kind', 'skills').stdout
    assert run('--resolve', '--kind', 'agents').stdout == run('--resolve', '--kind', 'subagents').stdout
    run('--resolve', '--kind', 'unknown', expected=1)
    run('--resolve', '--id', 'unknown.id', expected=1)
    run('--resolve', expected=1)
    write(catalog / 'index.json', {**index, 'order': [*order, order[0]]})
    assert 'duplicate IDs' in run('--check', source, expected=1).stderr
    write(catalog / 'index.json', index)
    first = catalog / (order[0] + '.json')
    item = json.loads(first.read_text(encoding='utf-8'))
    write(first, {**item, 'source_url': 'https:///missing-host'})
    assert 'missing HTTPS source URL' in run('--resolve', '--id', order[0], expected=1).stderr
    first.write_text('{"id": "duplicate", ' + json.dumps(item)[1:], encoding='utf-8')
    assert 'duplicate key id' in run('--resolve', '--id', order[0], expected=1).stderr
    write(first, {**item, 'quote': ''})
    assert 'invalid quote' in run('--resolve', '--id', order[0], expected=1).stderr
    for field in ('id', 'category', 'source', 'section', 'statement', 'quote', 'check'):
        write(first, {**item, field: ' '})
        assert f'invalid {field}' in run('--resolve', '--id', order[0], expected=1).stderr or (
            field == 'id' and 'ID does not match filename' in run('--resolve', '--id', order[0], expected=1).stderr), field
    write(first, item)
print('PASS: legacy parity, deterministic rendering, absolute path selection, empty/unknown/duplicate/missing-source rejection')
