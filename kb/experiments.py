"""Reproducible supporting measurements, separate from official benchmark."""
import argparse
import json
import random
import math
from collections import Counter
from statistics import median, quantiles
from . import config, llm, benchmark, agentic_rag, flat_rag, graph_rag, graph_build, compile_wiki
from .crawl import load_pages
from .retriever import Retriever, get_retriever
from .chunking import build_chunks

def save(name, data):
    (config.OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)); return data

def offline():
    pages=load_pages(); questions=benchmark.load_questions(); data={}
    sizes=sorted(pages,key=lambda p:len(p['markdown']))
    symbols = Counter(s for page in pages for s in set(page['symbols']))
    top_symbols = sorted(symbols.items(), key=lambda item: (-item[1], item[0]))[:15]
    data['corpus']=dict(sections=dict(Counter(p['section'] for p in pages)),shortest=[sizes[0]['slug'],len(sizes[0]['markdown'])],longest=[sizes[-1]['slug'],len(sizes[-1]['markdown'])],symbols=top_symbols,duplicates=compile_wiki.find_near_duplicates(pages),question_types=dict(Counter(q['type'] for q in questions)))
    data['chunks']={}
    retrievers = {}
    for mode in ('fixed','heading'):
        cs=build_chunks(mode); lengths=sorted(len(c['text']) for c in cs)
        data['chunks'][mode]=dict(count=len(cs),median=median(lengths),max=lengths[-1])
        retrievers[mode] = Retriever(cs, use_embeddings=False)
    data['retrieval']=[]
    for q in questions:
        row=dict(id=q['id'],gold=q['gold_pages'])
        for mode in ('fixed','heading'):
            slugs=[c['slug'] for c in retrievers[mode].search(q['question'],6)]
            row[mode]=dict(top6=slugs,recall=benchmark.page_recall(slugs,q['gold_pages']))
        data['retrieval'].append(row)
    return save('offline_evidence.json',data)

def graph_evidence():
    g=graph_build.load(); q=next(q for q in benchmark.load_questions() if q['id']=='q11'); question=q['question']
    data=dict(nodes=dict(Counter(d.get('type') for _,d in g.nodes(data=True))),edges={f'{a}/{b}':n for (a,b),n in Counter((d.get('layer'),d.get('relation')) for *_,d in g.edges(data=True)).items()})
    source_slugs = {p['slug'] for p in load_pages()}
    audits = sorted(path for path in (config.OUT / 'triple_audit').glob('*.json')
                    if path.stem in source_slugs and f'page:{path.stem}' in g)
    totals=Counter()
    for path in audits: totals.update(json.loads(path.read_text()))
    data['triple_audit']=dict(pages_audited=len(audits),counts=dict(totals),rejected_pct={k:100*totals[k]/totals['candidates'] if totals['candidates'] else None for k in ('ontology','evidence','invalid_shape')})
    data['q11']={'gold':q['gold_pages'],'flat_top6':[c['slug'] for c in get_retriever().search(question,6)]}
    old=graph_rag.HUB_DEGREE
    try:
        for name, threshold in [('cutoff',old),('no_cutoff',max(dict(g.degree()).values())+1)]:
            graph_rag.HUB_DEGREE=threshold
            start=graph_rag.seeds(question,g); nodes,edges=graph_rag.expand(g,start); context,ps=graph_rag.textualize(g,question,nodes,edges)
            row=dict(seeds=start,nodes=len(nodes),edges=len(edges),reached_pages=sorted(n[5:] for n in nodes if n.startswith('page:')),context_pages=ps,recall=benchmark.page_recall(ps,q['gold_pages']),context_tokens=llm.approx_tokens(context))
            if config.LLM_PROVIDER!='stub': row['answer']=flat_rag.generate(question,context); row['judge']=benchmark.judge(q,row['answer'])
            data['q11'][name]=row
    finally: graph_rag.HUB_DEGREE=old
    data['provider']=config.LLM_PROVIDER
    return save('graph_evidence.json',data)

def traces():
    if config.LLM_PROVIDER=='stub': raise RuntimeError('Real provider required')
    if benchmark.RESULTS.is_file():
        measured = {
            (row["system"], row["id"]): row
            for row in map(json.loads, benchmark.RESULTS.read_text().splitlines())
        }
        captures = []
        for question in benchmark.load_questions():
            question_id = question["id"]
            agentic = measured.get(("agentic", question_id))
            flat = measured.get(("flat", question_id))
            if agentic and flat and agentic.get("trace") is not None and not (agentic["error"] or flat["error"]):
                captures.append(dict(id=question_id, agentic=agentic, flat=flat))
        if len(captures) == len(benchmark.load_questions()):
            return save("agentic_traces.json", captures)
    rows=[]
    for q in benchmark.load_questions():
        llm.reset_usage(); a=agentic_rag.answer(q['question']); u=llm.reset_usage()
        f=flat_rag.answer(q['question']); v=llm.reset_usage()
        usage=lambda x:dict(calls=x.calls,input_tokens=x.input_tokens,output_tokens=x.output_tokens,cost=x.cost_usd())
        rows.append(dict(id=q['id'],agentic=a,flat=f,agentic_usage=usage(u),flat_usage=usage(v)))
        save('agentic_traces.json',rows)
        if any(r['agentic']['steps']==1 and r['agentic']['sufficient'] for r in rows) and any(any(t['action']=='follow_links' and t.get('added') for t in r['agentic']['trace']) for r in rows) and q['type']=='unanswerable': break
    return rows

def stats():
    rows={(r['system'],r['id']):r for r in map(json.loads,benchmark.RESULTS.read_text().splitlines())}
    systems=list(benchmark._systems()); ids=[q['id'] for q in benchmark.load_questions()]
    expected = {(system, question_id) for system in systems for question_id in ids}
    if not expected <= rows.keys():
        raise RuntimeError('Benchmark incomplete')
    errors = sorted(key for key in expected if rows[key].get('error'))
    if errors:
        raise RuntimeError(f'Benchmark contains failed runs: {errors}')
    costs=json.loads((config.OUT/'index_costs.json').read_text()); rng=random.Random(17)
    avg=lambda xs:sum(xs)/len(xs)
    data=dict(errors={s:sum(bool(rows[s,i]['error']) for i in ids) for s in systems},break_even={},bootstrap={},bonus={})
    for s in systems:
        if s=='flat': continue
        ds=[rows[s,i]['score']-rows['flat',i]['score'] for i in ids]
        samples = [avg(rng.choices(ds, k=len(ds))) for _ in range(1000)]
        percentiles = quantiles(samples, n=40, method="inclusive")
        data['bootstrap'][s] = dict(delta=avg(ds), ci95=[percentiles[0], percentiles[-1]], seed=17)
        if s in costs:
            saving=avg([rows['flat',i]['cost_usd']-rows[s,i]['cost_usd'] for i in ids]); data['break_even'][s]=math.ceil(costs[s]['cost_usd']/saving) if saving>0 else None
        if s in ('graph','hybrid'):
            subset=[i for i in ids if rows[s,i]['type'] in ('multi_hop','cross_component','conflict')]
            delta=avg([rows[s,i]['score']-rows['flat',i]['score'] for i in subset]); data['bonus'][s]=dict(ids=subset,delta=delta,threshold_met=delta>=0.15)
    sample = [q for q in benchmark.load_questions()
              if q['id'] in ('q01', 'q06', 'q11', 'q21', 'q25')]
    save('manual_review_blind.json', [
        dict(question=q, system='hybrid', answer=rows['hybrid', q['id']]['answer'],
             pages=rows['hybrid', q['id']]['pages'])
        for q in sample
    ])
    data['manual_review'] = [
        dict(question=q, system='hybrid', result=rows['hybrid', q['id']])
        for q in sample
    ]
    return save('analysis_evidence.json',data)

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('mode',choices=['offline','graph','traces','stats']); a=p.parse_args(); print(json.dumps({'offline':offline,'graph':graph_evidence,'traces':traces,'stats':stats}[a.mode](),ensure_ascii=False,indent=2))
