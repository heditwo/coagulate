#!/usr/bin/env python3
"""Extracts vanilla text component codec vectors from an orchestrate run. Standard library only."""
import json
import sys
# Usage: extract_text_vectors.py RUN_FOLDER  (an orchestrate run of harness/scenarios/protocol-text-vectors.json,
# vanilla only). Writes ~/.cache/coagulate/text-codec/vanilla-text.jsonl for pkg/component's text tests.
run = sys.argv[1]
d = json.load(open(run + '/protocol-text-vectors/java-ref/result.json'))
prefix = 'tellraw @a '
cases = [s['input'][len(prefix):] for s in d['steps'] if s['phase'] == 'steps' and s['kind'] == 'rcon' and s['input'].startswith(prefix)]
st = [s for s in d['steps'] if s['phase']=='steps'][2:]
out = []
for i,c in enumerate(cases):
    t, rep, get, _ = st[4*i:4*i+4]
    o = {"input": c}
    tr = t['output']
    if tr == 'No player was found':
        pre = '0, -60, 0 has the following block data: '
        assert get['output'].startswith(pre), get['output']
        o["encoded"] = get['output'][len(pre):]
    else:
        pre = "Invalid chat component '"
        assert tr.startswith(pre), tr
        cut = tr.rfind("'...")
        o["error"] = tr[len(pre):cut]
        mpre = "Malformed 'minecraft:custom_name' component: '"
        assert rep['output'].startswith(mpre) and rep['output'][len(mpre):].startswith(o["error"]), rep['output']
    out.append(o)
import os
os.makedirs(os.path.expanduser('~/.cache/coagulate/text-codec'), exist_ok=True)
with open(os.path.expanduser('~/.cache/coagulate/text-codec/vanilla-text.jsonl'),'w') as f:
    for o in out: f.write(json.dumps(o)+"\n")
print(len(out), sum(1 for o in out if 'error' in o))
