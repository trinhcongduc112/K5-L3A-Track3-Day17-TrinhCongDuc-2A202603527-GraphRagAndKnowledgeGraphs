"""Optional bonus: community summaries, separate from the six-system benchmark."""
import argparse
import json
import re
import networkx as nx
from . import config, llm, graph_build, graph_rag, benchmark
from .crawl import load_pages
from .flat_rag import generate
from .retriever import BM25, tokenize
from .compile_wiki import _save_index_cost

PATH = config.OUT / 'community_summaries.json'
SYSTEM = ('Summarize this community of SDK documentation. Use only supplied source text. '
          'Cover distinct features, dependencies, limitations and contradictions. '
          'Cite each factual statement with the original [slug]. Do not invent facts.')

def build():
    g = graph_build.load()
    pages = {p['slug']:p for p in load_pages()}
    if {n[5:] for n in g if n.startswith('page:')} != set(pages):
        raise RuntimeError('Build the full graph first')
    # Page projection: relationships plus shared entity connections.
    h = nx.Graph(); h.add_nodes_from(pages)
    def connect(a,b,w):
        if a!=b and a in pages and b in pages:
            h.add_edge(a,b,weight=h.get_edge_data(a,b,{}).get('weight',0)+w)
    for u,v,d in g.edges(data=True):
        if u.startswith('page:') and v.startswith('page:') and d.get('relation') in ('RELATED','LINKS_TO'):
            connect(u[5:],v[5:],d.get('weight',1))
    communities = sorted((sorted(c) for c in nx.community.louvain_communities(h,weight='weight',seed=17)),key=lambda c:(-len(c),c))
    llm.reset_usage()
    batches = []
    for community_id, members in enumerate(communities):
        for offset in range(0, len(members), 5):
            block = members[offset:offset + 5]
            context = '\n\n'.join(
                f'[{slug}] {pages[slug]["title"]}\n{pages[slug]["markdown"][:5000]}'
                for slug in block
            )
            batches.append((community_id, context))
    parts = [[] for _ in communities]
    excerpts = llm.pmap(
        lambda batch: llm.chat(batch[1], system=SYSTEM, tier='strong', max_tokens=1200),
        batches,
    )
    for (community_id, _), excerpt in zip(batches, excerpts):
        parts[community_id].append(excerpt)

    def combine(excerpts):
        if len(excerpts) == 1:
            return excerpts[0]
        return llm.chat('\n\n'.join(excerpts), system=SYSTEM, tier='strong', max_tokens=2400)

    summaries = llm.pmap(combine, parts)
    rows = [
        dict(id=community_id, pages=members, text=summary)
        for community_id, (members, summary) in enumerate(zip(communities, summaries))
    ]
    u=llm.reset_usage(); PATH.write_text(json.dumps(rows,indent=2,ensure_ascii=False))
    stats=dict(communities=len(rows),sizes=[len(r['pages']) for r in rows],modularity=nx.community.modularity(h,[set(c) for c in communities],weight='weight'),calls=u.calls,input_tokens=u.input_tokens,output_tokens=u.output_tokens,llm_seconds=u.seconds,cost_usd=u.cost_usd())
    _save_index_cost('global_summaries',stats); return stats

def answer(question):
    rows=json.loads(PATH.read_text()); known={p['slug'] for p in load_pages()}
    scores=BM25([tokenize(r['text']) for r in rows]).scores(tokenize(question))
    # Global questions benefit from coverage, including communities with few lexical matches.
    context='\n\n'.join(rows[i]['text'] for i in sorted(range(len(rows)),key=lambda i:-scores[i]))
    pages=list(dict.fromkeys(s for s in re.findall(r'\[([a-z0-9-]+)\]',context) if s in known))
    return dict(answer=generate(question,context),pages=pages,context_tokens=llm.approx_tokens(context))

def evaluate():
    if config.LLM_PROVIDER=='stub': raise RuntimeError('Use a real provider for bonus evaluation')
    rows=[]
    for q in benchmark.load_questions():
        if q['type']=='aggregation':
            rows.extend([benchmark.run_one('graph',graph_rag.answer,q),benchmark.run_one('global_summaries',answer,q)])
    (config.OUT/'global_eval.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False)); return rows

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--evaluate',action='store_true'); args=p.parse_args()
    if config.LLM_PROVIDER=='stub': raise SystemExit('Configure real provider before building summaries')
    print(json.dumps(evaluate() if args.evaluate else build(),indent=2,ensure_ascii=False))
