"""Build the verified RC4 archive and static report locally without publishing them."""
from pathlib import Path
import hashlib
import argparse
import re
import shutil
import subprocess
import sys

from release_rc4 import source, root


def package(output, marked):
    subprocess.run([sys.executable, str(source/'verify.py')],check=True)
    allowed = {'README.md','methods.md','protocol.md','confirmation.md','confirmation-lock.json',
               'metrics.json','frozen-policies.json','calibration.csv','ordered-pairs.csv',
               'standalone.csv','confirmation.csv','format-sensitivity.csv','tradeoffs.png','verify.py'}
    if {p.name for p in source.iterdir() if p.is_file()} != allowed:
        raise ValueError('Unexpected package contents')
    for name in allowed:
        path = source/name
        if path.is_symlink() or (path.suffix != '.png' and re.search(
                r'(?:/home/|/projects/|/srv/|Bearer |sk-[a-zA-Z0-9_-]{20,}|request_id|response_text|correct_index|authorization:)',
                path.read_text(), re.I)):
            raise ValueError(f'Review {name} before packaging')
    output.mkdir()
    # GitHub navigation points outside the archive. Preserve the original RC4 bytes.
    readme = (source/'README.md').read_text()
    offline = re.sub(r'<!-- github-only -->.*?<!-- /github-only -->\n\n', '', readme, flags=re.S)
    (output/'README.md').write_text(offline)
    archive = output/'model-cascade-bench-six-model-rc4.tar.gz'
    subprocess.run(['tar','--sort=name','--mtime=@0','--mode=0644','--owner=0','--group=0',
                    '--numeric-owner','-czf',str(archive.resolve()),
                    '-C',str(output.resolve()),'README.md','-C',str(source.resolve()),*sorted(allowed - {'README.md'})],check=True)
    checksums = output/'SHA256SUMS'
    checksums.write_text(f'{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n')
    dist = output/'dist'
    dist.mkdir()
    for path in (archive,checksums):
        shutil.copyfile(path,dist/path.name)
    shutil.copyfile(root/'release_report.css',dist/'report.css')
    shutil.copyfile(root/'assets/cascade.png',dist/'cascade.png')
    shutil.copyfile(root/'assets/model-cascade.gif',dist/'model-cascade.gif')
    for name in sorted(allowed):
        if not name.endswith('.md'):
            shutil.copyfile(source/name,dist/name)
            continue
        content = subprocess.check_output([marked,str(output/name if name == 'README.md' else source/name)],text=True)
        content = re.sub(r'href="(methods|protocol|confirmation)\.md(?=["#])',r'href="\1.html',content)
        content = re.sub(r'<h2>([A-Za-z0-9 ]+)</h2>',
                         lambda m: f'<h2 id="{m[1].lower().replace(" ", "-")}">{m[1]}</h2>',content)
        title = re.search(r'<h1>(.+?)</h1>',content)[1]
        page = 'index.html' if name=='README.md' else name.replace('.md','.html')
        share = ''
        if page == 'index.html':
            url = 'https://fatgeek.github.io/model-cascade-bench/'
            diagram = ('<p><img src="model-cascade.gif" alt="Of 800 questions, 626 used Jev’s answer directly. '
                       'The other 174 went to Claude Haiku because Jev’s confidence was below 0.70."></p>')
            content, inserted = re.subn(r'(<h2 id="executive-summary">.*?</h2>\s*<p>.*?</p>)',
                                        lambda m: m[0] + '\n' + diagram, content, count=1, flags=re.S)
            if not inserted:
                raise ValueError('Missing executive summary for the routing diagram')
            content = content.replace('</h1>', '</h1><img src="cascade.png" alt="A ribbon of light divides and rejoins across a mountain valley at dusk">', 1)
            summary = ('I replayed 30 two-model routes on 800 four-choice questions. '
                       'Jev and Haiku scored 783/800 at an estimated 41.9% lower cost than GPT-OSS, which scored 780/800.')
            share = f'''<link rel="canonical" href="{url}">
<meta name="description" content="{summary}">
<meta property="og:type" content="article">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{title} | Model Cascade Bench">
<meta property="og:description" content="{summary}">
<meta property="og:image" content="https://fatgeek.github.io/model-cascade-bench/cascade.png">
<meta property="og:image:alt" content="A ribbon of light divides and rejoins across a mountain valley at dusk">
<meta name="twitter:card" content="summary_large_image">'''
        (dist/page).write_text(f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Model Cascade Bench RC4</title>
{share}
<link rel="stylesheet" href="report.css">
</head>
<body>
<header><nav aria-label="Report navigation">
<a class="brand" href="./">Model Cascade Bench · RC4</a>
<a href="methods.html">Methods</a>
<a href="protocol.html">Protocol</a>
<a href="confirmation.html">Confirmation plan</a>
<a href="https://github.com/fatgeek/model-cascade-bench">GitHub</a>
</nav></header>
<main>{content}
<section class="archive"><h2>Download the results</h2>
<p><a href="{archive.name}">Six-model RC4 archive</a> · <a href="SHA256SUMS">SHA-256 checksum</a></p>
</section></main></body></html>
''')
    # LAN preview snapshots exclude archives. Keep the download on the staged site only.
    preview = output/'preview'
    preview.mkdir()
    for file in dist.iterdir():
        if file.name in (archive.name,checksums.name):
            continue
        if file.suffix=='.html':
            page = re.sub(r'<section class="archive">.*?</section>', '', file.read_text(),flags=re.S)
            (preview/file.name).write_text(page)
        else:
            shutil.copyfile(file,preview/file.name)
    for path in [*dist.glob('*.html'),*preview.glob('*.html')]:
        for url in re.findall(r'(?:src|href)="([^"]+)"',path.read_text()):
            if url.startswith('https://'):
                continue
            filename, _, fragment = url.partition('#')
            target = path.parent/filename if filename else path
            if not target.exists() or (fragment and f'id="{fragment}"' not in target.read_text()):
                raise ValueError(f'Broken link {path.name} {url}')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--marked',default='marked',help='Path to the Marked CLI')
    args = parser.parse_args()
    package(args.output,args.marked)
