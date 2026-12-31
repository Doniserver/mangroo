import { Activity, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowRight, Presentation, X } from 'lucide-react'
import { counterEvidence, type Analysis, type Citation } from '../api'
import { citationLabel, Inline, matchesSource } from './CitationReader'
import './FocusEdition.css'

type Props = {
  data: Analysis
  onJournal: (quote:string)=>void
  onCompare: (query:string)=>void
  children: ReactNode
  actions?: ReactNode
}

const lenses = { easy:'핵심부터', five_w:'사실관계', with_counter:'반론까지' }
type Lens = keyof typeof lenses
const defaults = { lens:'easy' as Lens, compact:false, sans:false, original:true }
const storageKey = 'mangroo.focus'
const sections = ['#compare','#story','#questions','#audit','#article','#related']

function preferences() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (saved && Object.hasOwn(lenses,saved.lens)) return {
      lens:saved.lens as Lens, compact:saved.compact===true, sans:saved.sans===true, original:saved.original===true
    }
  } catch { return defaults }
  return defaults
}

function Link({url,children}:{url:string;children:ReactNode}) {
  return /^https?:\/\//i.test(url) ? <a href={url} target="_blank" rel="noreferrer">{children} ↗</a> : <>{children}</>
}

function evidence(data:Analysis) {
  return data.claims.map(claim=>{
    const refs = claim.citations?.filter(r=>matchesSource(r,data.sources)) || []
    const confirmed = claim.verdict==='사실' && refs.some(r=>r.role==='filing' && claim.evidence_indices.includes(r.source_index))
    return {claim,refs,confirmed,indices:[...new Set(refs.map(r=>r.source_index))]}
  })
}
type Row = ReturnType<typeof evidence>[number]

function Quote({data,cite}:{data:Analysis;cite:Citation}) {
  const source = data.sources[cite.source_index-1]
  return <figure className="fe-quote">
    <blockquote>“{cite.quote}”</blockquote>
    <figcaption>{citationLabel[cite.role]} · <Link url={source.url}>[{cite.source_index}] {source.title || source.domain}</Link></figcaption>
  </figure>
}

function EvidenceMap({data,rows,onJournal,onCompare}:Omit<Props,'children'> & {rows:Row[]}) {
  const [index,pick] = useState(0)
  const [source,select] = useState<number>()
  const current = rows[index]
  if (!current) return <p>분리된 주장이 없습니다. <Link url={data.article.url}>기사 원문</Link></p>
  const {claim,refs,confirmed} = current
  const sources = [...new Set(rows.flatMap(r=>r.indices))].sort((a,b)=>a-b)
  const active = source ?? current.indices[0]
  const quotes = refs.filter(r=>r.source_index===active)
  return <section className="fe-map" aria-label="주장별 인용 지도">
    <div className="fe-line">
      <h2>주장 {rows.length}개와 인용 출처 {sources.length}곳</h2>
      <span>공시로 확인 {rows.filter(r=>r.confirmed).length}건</span>
    </div>
    <p>번호를 눌러 주장과 출처를 대조하세요. 선은 원문과 일치하는 인용을 뜻하며 사실 여부와는 다릅니다.</p>
    <div className="fe-scroll">
      <div style={{minWidth:`${Math.max(rows.length,sources.length)*3}rem`}}>
        <div className="fe-nodes">{rows.map((r,i)=>
          <button key={i} aria-pressed={index===i} title={r.claim.text} aria-label={`주장 ${i+1}: ${r.claim.text}`}
            onClick={()=>{pick(i);select(undefined)}}>{String(i+1).padStart(2,'0')}</button>)}</div>
        {sources.length>0 && <>
          <svg className="landscape fe-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {rows.flatMap((r,i)=>r.indices.map(n=>{
              const x = (i+.5)*100/rows.length
              const y = (sources.indexOf(n)+.5)*100/sources.length
              return <path key={`${i}-${n}`} d={`M${x} 0 C${x} 56 ${y} 44 ${y} 100`}
                vectorEffect="non-scaling-stroke" className={index===i ? active===n?'chosen':'linked':''}/>
            }))}
          </svg>
          <div className="fe-nodes">{sources.map(n=>
            <button key={n} aria-pressed={n===active} title={data.sources[n-1].title} aria-label={`출처 ${n}: ${data.sources[n-1].title}`}
              onClick={()=>{if (!current.indices.includes(n)) pick(rows.findIndex(r=>r.indices.includes(n)));select(n)}}>[{n}]</button>)}</div>
        </>}
      </div>
    </div>
    <div className="fe-pair" aria-live="polite">
      <div>
        <strong>주장 {index+1}　/　{confirmed?'공시로 확인':'독립 확인 전'}</strong>
        <p className="fe-statement">{claim.text}</p>
        <p>{claim.nuance.join(' ')}</p>
        <div className="fe-actions">
          <button onClick={()=>onJournal(claim.text)}>기록하기</button>
          <button onClick={()=>onCompare(claim.text)}>이 주장으로 비교 <ArrowRight/></button>
        </div>
      </div>
      <div>{quotes.length ? quotes.map((ref,i)=><Quote key={i} cite={ref} data={data}/>) :
        <p>원문과 일치하는 인용이 없습니다. <Link url={data.article.url}>기사 원문</Link></p>}</div>
    </div>
  </section>
}

function Slides({data,rows,lines}:{data:Analysis;rows:Row[];lines:string[]}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [page,set] = useState(0)
  const slides = [
    {label:'기사',title:data.article.title,body:<Link url={data.article.url}>{data.article.sitename || data.article.domain || '원문'}</Link>},
    ...lines.map(line=>({label:'요약',title:line,body:null})),
    ...(data.story?.hero_numbers || []).map(item=>({label:item.label,title:item.value,body:<p>{item.delta_note} <Link url={data.article.url}>기사 원문</Link></p>})),
    ...rows.map(({claim,refs,confirmed})=>({label:confirmed?'공시로 확인':'주장 · 독립 확인 전',title:claim.text,
      body:<>{claim.nuance.join(' ')}{refs.map((ref,i)=><Quote key={i} data={data} cite={ref}/>)}</>})),
    ...(data.decision?.action_deck.sharp_questions || []).map(q=>({label:'토론 질문',title:q,body:null}))
  ]
  const slide = slides[page]
  const move = (step:number)=>set(Math.max(0,Math.min(slides.length-1,page+step)))
  return <>
    <button className="fe-show" onClick={()=>{set(0);dialog.current?.showModal()}}><Presentation/>발표</button>
    <dialog ref={dialog} className="fe-slides" aria-label="분석 발표" onKeyDown={e=>{
      if (e.key==='ArrowRight') move(1)
      if (e.key==='ArrowLeft') move(-1)
    }}>
      <div className="fe-line"><strong>{slide.label}</strong><button onClick={()=>dialog.current?.close()}>발표 종료 <X/></button></div>
      <div key={page} className="fe-stage" aria-live="polite">
        <h2><Inline text={slide.title} data={data}/></h2>{slide.body}
      </div>
      <div className="fe-line">
        <button disabled={!page} onClick={()=>move(-1)}><ArrowLeft/>이전</button>
        <span>{page+1} / {slides.length}</span>
        <button disabled={page===slides.length-1} onClick={()=>move(1)}>다음<ArrowRight/></button>
      </div>
      <progress value={page+1} max={slides.length} aria-label="발표 진행률"/>
    </dialog>
  </>
}

export default function FocusEdition(props:Props) {
  return <Edition key={props.data.id} {...props}/>
}

function Edition({data,children,onJournal,onCompare,actions}:Props) {
  const [prefs,change] = useState(preferences)
  const [hash,jump] = useState(()=>location.hash)
  const original = prefs.original || sections.includes(hash)
  useEffect(()=>{
    const follow = ()=>jump(location.hash)
    window.addEventListener('hashchange',follow)
    return ()=>window.removeEventListener('hashchange',follow)
  },[])
  useLayoutEffect(()=>{
    if (!sections.includes(hash)) return
    const target = document.getElementById(hash.slice(1))
    if (target instanceof HTMLDetailsElement) target.open = true
    target?.scrollIntoView()
  },[hash])
  const update = (patch:Partial<typeof prefs>)=>{
    const next = {...prefs,...patch}
    change(next)
    try { localStorage.setItem(storageKey,JSON.stringify(next)) } catch { return }
  }
  const rows = evidence(data)
  const lines = data.summary[prefs.lens]
  const story = data.story
  return <>
    <div className="fe" data-compact={prefs.compact} data-sans={prefs.sans}>
      <div className="fe-tools">
        <button aria-pressed={!original} onClick={()=>{
          if (sections.includes(hash)) { history.replaceState(history.state,'',location.pathname+location.search);jump('') }
          update({original:false})
        }}>맞춤판</button>
        <button aria-pressed={original} onClick={()=>update({original:true})}>전체</button>
        <Slides key={prefs.lens} data={data} lines={lines} rows={rows}/>
        {actions}
      </div>
      {!original && <>
        <div className="fe-line fe-meta">
          <Link url={data.article.url}>{data.article.sitename || data.article.domain || '기사 원문'}　{data.article.published_at?.slice(0,10)}</Link>
          <div>{(Object.keys(lenses) as Lens[]).map(lens=><button key={lens} aria-pressed={prefs.lens===lens}
            onClick={()=>update({lens})}>{lenses[lens]}</button>)}
            <button aria-pressed={prefs.compact} onClick={()=>update({compact:!prefs.compact})}>짧게</button>
            <button aria-pressed={prefs.sans} onClick={()=>update({sans:!prefs.sans})}>고딕체</button>
          </div>
        </div>
        <h1>{data.article.title}</h1>
        <div className="fe-copy">
          {(prefs.compact?lines.slice(0,1):lines).map((line,i)=><p key={i}><Inline text={line} data={data}/></p>)}
          {prefs.lens==='with_counter' && counterEvidence(data).map(row=><p key={row.url}>
            <Link url={row.url}>{row.title}</Link>
          </p>)}
        </div>
        {!!story?.hero_numbers.length && <dl className="fe-numbers">{story.hero_numbers.map((item,i)=>
          <div key={i}><dt>{item.label}</dt><dd>{item.value}</dd>{!prefs.compact && <dd>{item.delta_note}</dd>}</div>)}</dl>}
        <EvidenceMap data={data} rows={rows} onJournal={onJournal} onCompare={onCompare}/>
        <div className="fe-actions"><a href="#compare">근거 대조</a><a href="#questions">이어 묻기</a>
          <button onClick={()=>update({original:true})}>전체 분석 펼치기 <ArrowRight/></button>
        </div>
      </>}
    </div>
    <Activity mode={original?'visible':'hidden'}>{children}</Activity>
  </>
}
