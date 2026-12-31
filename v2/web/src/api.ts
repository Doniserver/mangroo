export const samples = [
  ['반도체 산업 기상도', 'https://www.yna.co.kr/view/AKR20261228061100003'],
  ['머스크 그록 4.8', 'https://www.aitimes.com/news/articleView.html?idxno=218906'],
  ['한국은행 거시', 'https://www.yna.co.kr/view/AKR20261226048700002'],
] as const

export type Source = {
  title: string; url: string; domain: string; tier: string; published_at: string
  kind: 'article' | 'cross' | 'opposition' | 'wiki' | 'dart'; text: string
}
export type Claim = {
  text: string; category: string; verdict: string; nuance: string[]; evidence_indices: number[]
}
export type Article = Source & { via: string }
export type Summary = Record<'easy' | 'five_w' | 'with_counter', string[]>
export type Band = {label:string; count:number; tone:string}
export type Viz = {
  warning_poster:{headline_signal:string; total_sources:number; independent_count:number; deduped_count:number; bands:Band[];total_claims?:number;claim_bands?:Band[]}
  swimlane:{lanes:string[];events:{date:string;lane:string;title:string;url:string;tier:string;weight:number}[];trend:{date:string;count:number}[]}
  relation_sankey:{nodes:{name:string;group:string}[];links:{source:string;target:string;value:number}[];
    evidence?:{source_index:number;excerpt:string;actor:string;sector:string;cause:string;kind:string}[]}
  breakdown_pl:{waterfall:{name:string;delta:number;kind:string}[];tree:{
    category:string;prev_label:string;curr_label:string;delta_note:string;children:{name:string;status:string;note:string}[]
  }[]}
  keyword_basket:{keyword:string;support:number;lift:number;wiki_summary:string;wiki_url:string;
    related_sub:{term:string;lift:number;support:number;blurb:string;url:string}[];questions:{role:string;q:string}[]}[]
  source_audit:{kpi:{total:number;independent:number;deduped:number;verified_ratio:number};buckets:Band[];deduped_outlets:string[];rows:{
    reporter_or_org:string;byline_type:string;media:string;tier:string;date:string;title:string;url:string;status:string;claim_refs:number[]
  }[]}
}
export const TIMEOUT = {network:7000,analysis:150000,report:65000,undo:5000}
export type Analysis = {
  viz?:Viz
  id: string; input: string; article: Article; sources: Source[]; summary: Summary
  claims: Claim[]; timeline: {date:string; title:string; url:string; kind:string}[]
  counter_perspective: {title:string; lines:string[]; url:string} | null
  wiki_cards: {term:string; summary:string; url:string; for_me_one_liner:string; questions:string[]}[]
  model: string; trace: string[]
}
export type Dossier = { topic:string; markdown:string; personas:string[]; sources:Source[]; mode?:'storm'|'multi_perspective_gemini'|'extractive' }
export type Snapshot = { analyses:Analysis[]; storm:Dossier | Record<string,Dossier> }
export type Recent = {id:string; title:string; input:string}
export type Progress = Partial<Analysis> & { stage?: string; offline?:boolean }

export async function post<T>(path:string, body:unknown, timeout = TIMEOUT.network, signal?:AbortSignal): Promise<T> {
  const r = await fetch('/api/v2/'+path, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body), signal:AbortSignal.any([AbortSignal.timeout(timeout),...(signal?[signal]:[])])})
  if (!r.ok) throw Error((await r.json()).detail || '요청을 처리하지 못했습니다.')
  return r.json()
}

export async function snapshot():Promise<Snapshot> {
  const r = await fetch('/snapshot_v2.json', {signal:AbortSignal.timeout(TIMEOUT.network)})
  if (!r.ok) throw Error('저장본을 찾지 못했습니다.')
  return r.json()
}

export async function analyze(input:string, signal:AbortSignal, update:(progress:Progress)=>void) {
  const r = await fetch('/api/v2/analyze/stream', {method:'POST', body:JSON.stringify({input}),
    headers:{'Content-Type':'application/json'}, signal})
  if (!r.ok || !r.body || !r.headers.get('Content-Type')?.includes('text/event-stream')) throw Error('연결 오류')
  const stream = r.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const {value,done} = await stream.read()
    if (done) throw Error('분석 연결이 끊겼습니다.')
    buffer += value
    const frames = buffer.split('\n\n')
    buffer = frames.pop()!
    for (const frame of frames) {
      const [kind, line] = frame.split('\n')
      const data = JSON.parse(line.slice(6))
      if (kind === 'event: error') throw new RangeError(data.message)
      if (kind === 'event: done') return data as Analysis
      update(data)
    }
  }
}
